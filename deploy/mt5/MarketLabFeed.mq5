//+------------------------------------------------------------------+
//| MarketLabFeed.mq5 - sends XAUUSD prices from this MT5 terminal   |
//| to your MarketLab server. READ-ONLY: it contains no trading code |
//| (no OrderSend, no CTrade, no position functions) and never sends |
//| account details. It sends, every few seconds:                    |
//|   - the current bid and ask, with the broker's server time,      |
//|   - the latest COMPLETED 15-minute bars of the chart's symbol,   |
//|   - every 10 minutes, MT5's own economic calendar (MetaQuotes)  |
//|     for the chosen currencies, moderate and high importance,    |
//|     from yesterday to a week ahead (version 1.10 and later).     |
//|                                                                  |
//| Setup (once):                                                    |
//|  1. MT5 > Tools > Options > Expert Advisors: tick "Allow         |
//|     WebRequest for listed URL" and add                           |
//|     https://marketlab.kigalicoffeelab.online                     |
//|  2. Open MetaEditor (F4), File > Open this file, press Compile.  |
//|  3. Open an XAUUSD.m chart, drag "MarketLabFeed" from Navigator > |
//|     Expert Advisors onto it, paste your feed key (from the       |
//|     MarketLab "Live market" page) into FeedKey, set FeedSource   |
//|     to a short name for this computer ("mac", "server"), OK.     |
//| The Experts tab shows each delivery's result.                    |
//+------------------------------------------------------------------+
#property copyright "MarketLab"
#property version   "1.10"

input string FeedUrl         = "https://marketlab.kigalicoffeelab.online/feed/v1/bars";
input string FeedKey         = "";      // paste the key from MarketLab's Live market page
input int    IntervalSeconds = 5;       // how often to send (seconds)
input int    BackfillBars    = 1000;    // completed M15 bars sent on the first delivery (about 2 weeks)
input int    RecentBars      = 4;       // completed M15 bars sent on every later delivery
input string FeedSource      = "mac";   // a short name for this terminal: lowercase letters, digits, - or _
input bool   SendCalendar    = true;    // also send MT5's economic calendar
input string CalendarCurrencies = "USD"; // comma-separated, e.g. "USD,EUR"
input int    CalendarMinutes = 10;      // how often to send the calendar (minutes)

const string SCRIPT_VERSION = "1.10";
const int    MAX_EVENTS     = 400;
bool     g_backfilled   = false;
int      g_failures     = 0;
datetime g_calendarSent = 0;

int OnInit()
  {
   if(StringLen(FeedKey) < 20)
     {
      Print("MarketLabFeed: paste your feed key from MarketLab (Live market page) into the FeedKey setting.");
      return(INIT_PARAMETERS_INCORRECT);
     }
   if(IntervalSeconds < 2 || BackfillBars < 1 || BackfillBars > 2000 || RecentBars < 1 || RecentBars > 50
      || CalendarMinutes < 1 || StringLen(FeedSource) < 1 || StringLen(FeedSource) > 20)
     {
      Print("MarketLabFeed: IntervalSeconds >= 2, BackfillBars 1..2000, RecentBars 1..50, CalendarMinutes >= 1, "
            "FeedSource 1..20 characters.");
      return(INIT_PARAMETERS_INCORRECT);
     }
   EventSetTimer(IntervalSeconds);
   Print("MarketLabFeed ", SCRIPT_VERSION, " started on ", _Symbol, ". It only reads prices; it never trades.");
   SendPrices();
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
  }

void OnTimer()
  {
   SendPrices();
  }

string Num(const double value)
  {
   return DoubleToString(value, (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS));
  }

string Escape(const string text)
  {
   string out = text;
   StringReplace(out, "\\", "\\\\");
   StringReplace(out, "\"", "\\\"");
   return out;
  }

string CalendarNumber(const long raw)
  {
   if(raw == LONG_MIN)
      return "null";                            // no value published (yet)
   return DoubleToString((double)raw / 1000000.0, 6);
  }

// MT5's economic calendar for the chosen currencies: moderate and high importance, yesterday to a week ahead.
// Times are the broker's server time, like the bars. Returns "" if the calendar is unavailable.
string CalendarJson()
  {
   datetime now = TimeTradeServer();
   string currencies[];
   int n = StringSplit(CalendarCurrencies, ',', currencies);
   string out = "";
   int count = 0;
   for(int c = 0; c < n && count < MAX_EVENTS; c++)
     {
      string currency = currencies[c];
      StringTrimLeft(currency);
      StringTrimRight(currency);
      if(StringLen(currency) != 3)
         continue;
      MqlCalendarValue values[];
      int got = CalendarValueHistory(values, now - 86400, now + 7 * 86400, NULL, currency);
      for(int i = 0; i < got && count < MAX_EVENTS; i++)
        {
         MqlCalendarEvent ev;
         if(!CalendarEventById(values[i].event_id, ev))
            continue;
         if(ev.importance != CALENDAR_IMPORTANCE_MODERATE && ev.importance != CALENDAR_IMPORTANCE_HIGH)
            continue;
         if(count > 0)
            out += ",";
         out += "{\"id\":" + IntegerToString((long)values[i].id) + ",\"event\":" + IntegerToString((long)ev.id)
                + ",\"time\":" + IntegerToString((long)values[i].time) + ",\"mode\":\"" + EnumToString(ev.time_mode)
                + "\",\"importance\":\"" + EnumToString(ev.importance) + "\",\"currency\":\"" + currency
                + "\",\"name\":\"" + Escape(ev.name) + "\",\"actual\":" + CalendarNumber(values[i].actual_value)
                + ",\"forecast\":" + CalendarNumber(values[i].forecast_value)
                + ",\"previous\":" + CalendarNumber(values[i].prev_value)
                + ",\"revision\":" + IntegerToString(values[i].revision) + "}";
         count++;
        }
     }
   return out;
  }

void SendPrices()
  {
   int wanted = g_backfilled ? RecentBars : BackfillBars;
   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   // start position 1 = skip the bar that is still forming; only completed bars are sent
   int copied = CopyRates(_Symbol, PERIOD_M15, 1, wanted, rates);
   if(copied <= 0)
     {
      Print("MarketLabFeed: no M15 history yet for ", _Symbol, " (error ", GetLastError(), "); retrying.");
      return;
     }
   MqlTick tick;
   bool haveTick = SymbolInfoTick(_Symbol, tick);

   string body = "{\"version\":1,\"script_version\":\"" + SCRIPT_VERSION + "\",\"source\":\"" + Escape(FeedSource)
                 + "\",\"symbol\":\"" + Escape(_Symbol) + "\",\"timeframe\":\"M15\",";
   bool withCalendar = SendCalendar && TimeLocal() - g_calendarSent >= CalendarMinutes * 60;
   if(withCalendar)
      body += "\"calendar\":[" + CalendarJson() + "],";
   if(haveTick && tick.bid > 0 && tick.ask > 0)
      body += "\"quote\":{\"bid\":" + Num(tick.bid) + ",\"ask\":" + Num(tick.ask)
              + ",\"server_time\":" + IntegerToString((long)TimeTradeServer()) + "},";
   body += "\"bars\":[";
   for(int i = 0; i < copied; i++)
     {
      if(i > 0)
         body += ",";
      body += "[" + IntegerToString((long)rates[i].time) + "," + Num(rates[i].open) + "," + Num(rates[i].high)
              + "," + Num(rates[i].low) + "," + Num(rates[i].close) + "," + IntegerToString(rates[i].tick_volume)
              + "," + IntegerToString(rates[i].spread) + "]";
     }
   body += "]}";

   char data[];
   char result[];
   string resultHeaders;
   int size = StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(size > 0)
      ArrayResize(data, size - 1);            // drop the terminating zero
   string headers = "Content-Type: application/json\r\nX-MarketLab-Key: " + FeedKey + "\r\n";
   ResetLastError();
   int status = WebRequest("POST", FeedUrl, headers, 10000, data, result, resultHeaders);
   if(status == -1)
     {
      int err = GetLastError();
      g_failures++;
      if(err == 4014)
         Print("MarketLabFeed: MT5 blocked the request. Add https://marketlab.kigalicoffeelab.online under "
               "Tools > Options > Expert Advisors > Allow WebRequest for listed URL.");
      else if(g_failures <= 3 || g_failures % 60 == 0)
         Print("MarketLabFeed: could not reach MarketLab (error ", err, "); will keep trying.");
      return;
     }
   string reply = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   if(status == 200)
     {
      if(!g_backfilled || g_failures > 0)
         Print("MarketLabFeed: delivered ", copied, " bars. MarketLab replied: ", reply);
      g_backfilled = true;
      g_failures = 0;
      if(withCalendar)
         g_calendarSent = TimeLocal();
     }
   else
     {
      g_failures++;
      if(g_failures <= 3 || g_failures % 60 == 0)
         Print("MarketLabFeed: MarketLab refused the delivery (HTTP ", status, "): ", reply);
     }
  }
//+------------------------------------------------------------------+
