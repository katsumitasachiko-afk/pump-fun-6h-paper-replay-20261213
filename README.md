# Confirmed Survivor Pyramid

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/katsumitasachiko-afk/pump-fun-6h-paper-replay-20261213/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/katsumitasachiko-afk/pump-fun-6h-paper-replay-20261213/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

A paper trader for the six-hour Pump.fun replay. It watches dispersed demand
on established curves, waits for a confirmed rebound or continued rise, and
builds exposure through further confirmed buys only while the campaign has
a net profit cushion. A campaign can deploy up to **1.6 SOL** of principal;
every decision remains subject to pool depth and portfolio caps.

Integer liquidation estimates include curve fees, transaction fees and own
impact. A hard stop, profit target, trailing exit and portfolio drawdown
guards manage held positions. A paced fallback aims for 26 distinct qualifying
round trips when the main signal has not supplied enough breadth.

Run using Python 3.13, with no dependencies:

```sh
python3 -P -s main.py
```

Feed newline JSON in the `agent-fun/replay/v2` protocol: hello, batches, done.
The program flushes exactly one orders reply for each batch. Decisions use
only observed replay state and integer calculations. See [STRATEGY.md](STRATEGY.md)
for sizing, risk limits and the scope of local validation. MIT licensed.

Built for [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750).
