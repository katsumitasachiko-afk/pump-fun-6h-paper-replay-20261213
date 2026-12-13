# Confirmed Survivor Pyramid

Target harness: pumpfun-replay/v2. Wire protocol: agent-fun/replay/v2.
The objective is final cash PnL after fees, starting with 10 SOL, on the unseen
six hours after the competition closes. No external service or model is used.

## Entry and adds

Use observed eligible SOL-quoted CreateEvents and subsequent raw trade events.
Skip mayhem/cashback launches, completed curves, creator selling within90slots
and large sells within24slots (a sale ≥8% of pre-sale real quote reserves).
Main entries require age48–18000slots, real quote reserves18–110SOL, a1.6×
rise from creation, at least4 recent noncreator buyers across3slots and7
across5slots over the longer window, positive net demand and bounded buyer
concentration. Recent net flow must exceed0.35SOL and0.625% of real depth.

Two mechanisms qualify: a5–25% retreat from a proven2× high followed by a
1.5–8% rebound and returning buyers; or a measured3–15% rise over24slots
with longer confirmation and limited short acceleration. Both then need
another2buyers across2slots and0.15SOL net flow over2–24slots, with price
remaining within−1%/+4% of the armed signal.

An opening order targets0.55SOL. Up to3 adds target0.60SOL each, clipped to
a **1.6SOL cumulative buy-principal ceiling**. A main order below0.15SOL is
skipped. Adds need at least6% net campaign profit,10slots since the last buy,
renewed dispersed flow and separate confirmation. A continuation add needs
price≥110% of the previous decision reference and an eight-slot rise of at
least0.5%; a dip add needs its trough
above103% of that reference. Losing campaigns are never averaged down.
One later campaign is permitted only after a profitable completed main trip
and160slots of cooldown. Every trip has its own principal and cash accounting.

## Money and risk

Aggregate buys per mint per decision obey the stricter of100bps real reserve
or the hello cap. Held plus pending buy principal is capped at4.8SOL (or48%
of initial capital), with48% initial cash retained plus pending fees and exit
reserves. At most5 held/pending mints and16orders/batch, tightened by hello.
All monetary calculations and fee rounding use integers. Adjusted marks govern
decision quotes; raw observations alone govern features. Account/fills are
authoritative. Pending sells supply neither cash nor a free position slot.
The estimated flat-trip friction allowance is twice the sum of fee bps plus
170bps for main orders or300bps for coverage, capped at900bps; this lets the
same economic filter operate when the input fee schedule is stressed.

Main exits: net−15% stop, +100% profit target, a16% per-token liquidation
trail armed at+20%, permanently tightening to12% once net gain reaches60%; stale
180slots, maximum hold1200slots, or200slots without5% profit. Creator or
large selling triggers an urgent exit. New buys pause at20% drawdown;30%
drawdown or equity≤70% of initial permanently halts buys and requests flatten.
These thresholds trigger orders; gaps, latency and liquidity can cause larger
realized losses. Failed sells preserve exit intent, use new IDs, wait3slots
(12 after4errors), and widen slippage toward80%. Normal exits start18%,
urgent35%; buys4.5%. Partial liquidation retries the remainder.

## Breadth and bounded activity

Count only actual filled campaigns of at least0.01SOL after all tokens close.
Main trips count toward the26-mint target. After25minutes the fallback's due
count rises from4 to26 at4hours, reserving credit for currently qualifying
held/pending campaigns. Keep at most one0.020SOL fallback campaign open,
minimum0.014SOL. It exits after16slots (10after4h), net−6.5%/+12%, or stale
24slots. Filters widen at2h/4h from5/3/2SOL minimum reserves and4/3/2buyers,
retaining demand, age, price and sell vetoes. Coverage marked loss budget is
0.10SOL. Budget or risk exhaustion can prevent the bar on a hostile tape.

At most160 successfully bought mints and360 buy requests; sell retries retain
priority. No more than2 new buy orders per batch. Main positions can reserve
at most4 of5 slots while breadth is behind schedule. Stop new buys after
21000seconds and request exits after21200seconds; the harness owns completion
and final forced liquidation. Input block times and relative slot duration
drive pacing. No wall clock, RNG, environment tuning or mint identity lists.

## Evidence

The design was researched against the supplied source-withheld leaderboard;
titles suggest hypotheses and do not reveal rival code. A separate synthetic
driver tests protocol, accounting, failure recovery, breadth and fee/trend
sensitivity, with exact two-run reply comparisons. Synthetic profit is an
induced scenario result, not demonstrated market alpha. Official development,
final-window and Python3.13 sandbox validation belong to the coordinator.
