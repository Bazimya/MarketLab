//+------------------------------------------------------------------+
//| MarketLabFeed.mq5 - sends XAUUSD prices from this MT5 terminal   |
//| to your MarketLab server. READ-ONLY: it contains no trading code |
//| (no OrderSend, no CTrade, no position functions) and never sends |
//| account details. It sends, every few seconds:                    |
//|   - the current bid and ask, with the broker's server time,      |
//|   - the latest COMPLETED 15-minute bars of the chart's symbol.   |
//|                                                                  |
//| Setup (once):                                                    |
//|  1. MT5 > Tools > Options > Expert Advisors: tick "Allow         |
//|     WebRequest for listed URL" and add                           |
//|     https://marketlab.kigalicoffeelab.online                     |
//|  2. Open MetaEditor (F4), File > Open this file, press Compile.  |
//|  3. Open an XAUUSD.m chart, drag "MarketLabFeed" from Navigator > |
//|     Expert Advisors onto it, paste your feed key (from the       |
//|     MarketLab "Live market" page) into FeedKey, press OK.        |
//| The Experts tab shows each delivery's result.                    |
//+------------------------------------------------------------------+
#property copyright "MarketLab"
#property version   "1.00"

input string FeedUrl         = "https://marketlab.kigalicoffeelab.online/feed/v1/bars";
input string FeedKey         = "";      // paste the key from MarketLab's Live market page
input int    IntervalSeconds = 5;       // how often to send (seconds)
input int    BackfillBars    = 1000;    // completed M15 bars sent on the first delivery (about 2 weeks)
input int    RecentBars      = 4;       // completed M15 bars sent on every later delivery

const string SCRIPT_VERSION = "1.00";
bool g_backfilled = false;
int  g_failures   = 0;

int OnInit()
  {
   if(StringLen(FeedKey) < 20)
     {
      Print("MarketLabFeed: paste your feed key from MarketLab (Live market page) into the FeedKey setting.");
      return(INIT_PARAMETERS_INCORRECT);
     }
   if(IntervalSeconds < 2 || BackfillBars < 1 || BackfillBars > 2000 || RecentBars < 1 || RecentBars > 50)
     {
      Print("MarketLabFeed: IntervalSeconds >= 2, BackfillBars 1..2000, RecentBars 1..50.");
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

   string body = "{\"version\":1,\"script_version\":\"" + SCRIPT_VERSION + "\",\"symbol\":\"" + Escape(_Symbol)
                 + "\",\"timeframe\":\"M15\",";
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
     }
   else
     {
      g_failures++;
      if(g_failures <= 3 || g_failures % 60 == 0)
         Print("MarketLabFeed: MarketLab refused the delivery (HTTP ", status, "): ", reply);
     }
  }
//+------------------------------------------------------------------+
