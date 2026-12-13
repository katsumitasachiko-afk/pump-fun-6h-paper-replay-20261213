#!/usr/bin/env python3
"""Confirmed Survivor Pyramid: deterministic actions from a causal replay."""

import json
import sys
from collections import deque


PROTOCOL = "agent-fun/replay/v2"
LAMPORTS = 1_000_000_000
BASIS = 10_000
PRICE_SCALE = 10**24
SOL_QUOTE = "11111111111111111111111111111111"
TRIP_FLOOR = 10_000_000
CAMPAIGN_CAP = 1_600_000_000
PORTFOLIO_CAP = 4_800_000_000
COVERAGE_TARGET = 26
PAUSE_DD_BPS = 2000
FLATTEN_DD_BPS = 3000


def curve_from(message):
    return tuple(int(message.get(key, 0)) for key in (
        "virtual_quote_reserves", "virtual_token_reserves",
        "real_quote_reserves", "real_token_reserves"))


def spot(curve):
    q, t, _, _ = curve
    return q * PRICE_SCALE // t if q > 0 and t > 0 else 0


def charge(quote, bps):
    return (quote * bps + BASIS - 1) // BASIS


def sell_value(quantity, curve, rates, network):
    q, t, liquid, _ = curve
    if quantity < 1 or min(q, t, liquid) < 1:
        return 0
    gross = min(liquid, q * quantity // (t + quantity))
    return max(0, gross - charge(gross, rates[0])
               - charge(gross, rates[1]) - network)


def buy_preview(ceiling, curve, rates, network):
    """Conservative integer quote, including the hypothetical own impact."""
    q, t, liquid, available = curve
    if ceiling < 1 or min(q, t, available) < 1:
        return 0, 0
    low, high = 0, ceiling
    while low < high:
        probe = (low + high + 1) // 2
        if probe + charge(probe, rates[0]) + charge(probe, rates[1]) <= ceiling:
            low = probe
        else:
            high = probe - 1
    net = low
    tokens = min(available, max(0, net - 1) * t // (q + max(0, net - 1)))
    if not 0 < tokens < t:
        return 0, 0
    if tokens == available:
        net = tokens * q // (t - tokens) + 1
    debit = net + charge(net, rates[0]) + charge(net, rates[1])
    after = (q + net, t - tokens, liquid + net, available - tokens)
    return debit, sell_value(tokens, after, rates, network)


class Tape:
    __slots__ = ("born", "creator", "origin", "state", "rows", "last_slot",
                 "last_buy", "rates", "creator_exit", "large_exit", "ended")

    def __init__(self, creation):
        self.born = int(creation["slot"])
        self.creator = creation.get("creator", "")
        self.state = curve_from(creation)
        self.origin = spot(self.state)
        self.rows = deque(maxlen=512)
        self.rows.append((self.born, self.origin, False, "", 0))
        self.last_slot = self.born
        self.last_buy = False
        self.rates = (0, 0)
        self.creator_exit = self.large_exit = -10**12
        self.ended = False

    def append(self, trade):
        self.state = curve_from(trade)
        self.last_slot = int(trade["slot"])
        self.last_buy = bool(trade.get("is_buy"))
        wallet = trade.get("user", "")
        amount = int(trade.get("quote_amount", 0))
        self.rates = (int(trade.get("fee_basis_points", 0)),
                      int(trade.get("creator_fee_basis_points", 0)))
        self.rows.append((self.last_slot, spot(self.state), self.last_buy, wallet, amount))
        if not self.last_buy:
            if wallet and wallet == self.creator:
                self.creator_exit = self.last_slot
            if amount * 100 >= (self.state[2] + amount) * 8:
                self.large_exit = self.last_slot
        while len(self.rows) > 2 and self.rows[1][0] < self.last_slot - 720:
            self.rows.popleft()

    def flow(self, boundary):
        buys = sells = 0
        wallet_quotes, participants, buy_slots = {}, set(), set()
        for at, _, direction, wallet, amount in reversed(self.rows):
            if at <= boundary:
                break
            if direction:
                buys += amount
                if wallet:
                    wallet_quotes[wallet] = wallet_quotes.get(wallet, 0) + amount
                if wallet and wallet != self.creator:
                    participants.add(wallet)
                    buy_slots.add(at)
            else:
                sells += amount
        return buys, sells, len(participants), len(buy_slots), max(wallet_quotes.values(), default=0)

    def before(self, boundary):
        for at, price, _, _, _ in reversed(self.rows):
            if at <= boundary:
                return price
        return 0

    def swing(self, now, horizon=600):
        samples = [(r[0], r[1]) for r in self.rows if r[0] >= now - horizon and r[1] > 0]
        if not samples:
            return 0, 0, 0, 0
        index = max(range(len(samples)), key=lambda i: (samples[i][1], -samples[i][0]))
        top_slot, top_price = samples[index]
        bottom_slot, bottom_price = min(samples[index:], key=lambda r: (r[1], r[0]))
        return top_slot, top_price, bottom_slot, bottom_price


class PositionPlan:
    def __init__(self, style, generation=1):
        self.style = style
        self.generation = generation
        self.waiting = ""
        self.buy_tries = 0
        self.buy_fills = 0
        self.principal = 0
        self.debits = 0
        self.credits = 0
        self.started = -1
        self.last_add = -1
        self.reference = 0
        self.peak_unit = 0
        self.trail = False
        self.trail_width = 1600
        self.leave = ""
        self.retry_at = 0
        self.sell_errors = 0
        self.closed_at = -1

    def profit(self, liquidation=0):
        return self.credits + liquidation - self.debits


class PyramidTrader:
    def __init__(self, hello):
        if hello.get("protocol") != PROTOCOL:
            raise ValueError("Replay protocol mismatch")
        self.initial = int(hello["capital"]["lamports"])
        fees, caps = hello["fees"], hello["caps"]
        self.network = int(fees["base_fee_lamports"]) + int(fees["priority_fee_lamports"])
        self.fallback = (int(fees["protocol_bps_fallback"]), int(fees["creator_bps_fallback"]))
        self.position_cap = min(5, int(caps["max_open_positions"]))
        self.batch_cap = min(16, int(caps["max_orders_per_batch"]))
        self.depth_bps = min(100, int(caps["max_order_bps_of_real_reserve"]))
        self.exposure_cap = min(PORTFOLIO_CAP, self.initial * 48 // 100)
        self.cash_buffer = self.initial * 48 // 100
        self.cash = self.initial
        self.high_water = self.initial
        self.slot = 0
        self.first_slot = None
        self.first_time = None
        self.time_offset = 0
        self.elapsed = 0
        self.last_cleanup = 0
        self.tapes = {}
        self.plans = {}
        self.marks = {}
        self.positions = {}
        self.inflight = {}
        self.arms = {}
        self.counted = set()
        self.bought_mints = set()
        self.coverage_cash = 0
        self.frozen = False
        self.order_number = 0
        self.buy_orders = 0

    def fee_rates(self, mint):
        tape = self.tapes.get(mint)
        actual = tape.rates if tape else (0, 0)
        return tuple(max(a, b) for a, b in zip(actual, self.fallback))

    def curve(self, mint):
        tape, mark = self.tapes.get(mint), self.marks.get(mint)
        if mark and (tape is None or mark[0] >= tape.last_slot):
            return mark[1]
        return tape.state if tape else (0, 0, 0, 0)

    def occupied(self):
        return set(self.positions).union(row[0] for row in self.inflight.values() if row[1] == "buy")

    def ingest(self, batch):
        self.slot = int(batch["slot"])
        if self.first_slot is None:
            self.first_slot = self.slot
        self.elapsed = max(self.elapsed, (self.slot - self.first_slot) * 2 // 5)
        events = batch.get("events", [])
        observed_times = [int(e["block_time"]) for e in events if e.get("block_time") is not None]
        if observed_times:
            if self.first_time is None:
                self.first_time = min(observed_times)
                self.time_offset = self.elapsed
            self.elapsed = max(self.elapsed, self.time_offset + max(observed_times) - self.first_time)
        active = set()
        for event in events:
            mint, kind = event.get("mint"), event.get("event")
            if kind == "CreateEvent" and mint not in self.tapes:
                if (event.get("quote_mint") == SOL_QUOTE
                        and not event.get("is_mayhem_mode", False)
                        and not event.get("is_cashback_enabled", False)):
                    self.tapes[mint] = Tape(event)
            tape = self.tapes.get(mint)
            if tape is None:
                continue
            if kind == "TradeEvent":
                tape.append(event)
                active.add(mint)
            elif kind == "CompleteEvent":
                tape.ended = True
        for mark in batch.get("marks", []):
            self.marks[mark["mint"]] = (int(mark["slot"]), curve_from(mark))
        account = batch["account"]
        self.cash = int(account["cash_lamports"])
        self.positions = {p["mint"]: (int(p["token_amount"]), int(p["cost_lamports"]))
                          for p in account.get("positions", []) if int(p["token_amount"]) > 0}
        for fill in batch.get("fills", []):
            mint, identity = fill["mint"], fill["client_id"]
            intent = self.inflight.pop(identity, None)
            plan = self.plans.get(mint)
            if plan is None:
                continue
            if plan.waiting == identity:
                plan.waiting = ""
            succeeded = fill["status"] == "filled"
            quote = int(fill["quote_lamports"]) if succeeded else 0
            toll = int(fill["tx_fee_lamports"])
            if fill["side"] == "buy":
                plan.debits += quote + toll
                if succeeded:
                    plan.principal += quote
                    plan.buy_fills += 1
                    self.bought_mints.add(mint)
                    if plan.started < 0:
                        plan.started = int(fill["slot"])
                    plan.last_add = int(fill["slot"])
                    plan.reference = intent[4] if intent else spot(self.tapes[mint].state)
                else:
                    plan.retry_at = self.slot + 48
                if plan.style == "coverage":
                    self.coverage_cash -= quote + toll
            else:
                plan.credits += quote - toll
                if plan.style == "coverage":
                    self.coverage_cash += quote - toll
                if succeeded:
                    plan.sell_errors = 0
                    plan.retry_at = self.slot + 2
                else:
                    plan.sell_errors += 1
                    plan.retry_at = self.slot + (12 if plan.sell_errors >= 4 else 3)
        for mint, plan in self.plans.items():
            if plan.principal and plan.closed_at < 0 and mint not in self.positions and not plan.waiting:
                plan.closed_at = self.slot
                if plan.principal >= TRIP_FLOOR:
                    self.counted.add(mint)
        if self.slot - self.last_cleanup >= 512:
            protected = self.occupied()
            for mint in sorted(tuple(self.tapes)):
                tape = self.tapes[mint]
                if mint not in protected and (tape.ended or self.slot - tape.last_slot > 1800):
                    del self.tapes[mint]
                    self.marks.pop(mint, None)
                    self.arms.pop(mint, None)
            self.last_cleanup = self.slot
        return active.intersection(self.tapes)

    def eligible(self, tape, floor, age_min=48):
        return (not tape.ended and age_min <= self.slot - tape.born <= 18000
                and floor <= tape.state[2] <= 110 * LAMPORTS and min(tape.state) > 0
                and tape.last_slot == self.slot and tape.last_buy
                and self.slot - tape.creator_exit > 90 and self.slot - tape.large_exit > 24)

    def demand_ok(self, flow, buyers, slots, net, share=62, concentration=48):
        buys, sells, crowd, spread, largest = flow
        return (crowd >= buyers and spread >= slots and buys - sells >= net
                and buys * 100 >= (buys + sells) * share and largest * 100 <= buys * concentration)

    def entry_signal(self, tape):
        if not self.eligible(tape, 18 * LAMPORTS) or tape.origin <= 0:
            return "", 0
        price = spot(tape.state)
        if price * 10 < tape.origin * 16:
            return "", 0
        short = tape.flow(self.slot - 32)
        broad = tape.flow(self.slot - 120)
        if not self.demand_ok(short, 4, 3, max(350_000_000, tape.state[2] // 160)):
            return "", 0
        if not self.demand_ok(broad, 7, 5, 650_000_000, 60, 40):
            return "", 0
        top_at, top, low_at, low = tape.swing(self.slot)
        if top and low and 6 <= self.slot - top_at <= 240 and self.slot - low_at <= 40:
            recovery = tape.flow(low_at)
            if (top >= tape.origin * 2 and top * 7500 <= price * BASIS <= top * 9500
                    and low * 10150 <= price * BASIS <= low * 10800
                    and self.demand_ok(recovery, 3, 2, 250_000_000, 60, 60)):
                return "dip", short[2] * 100 + (short[0] - short[1]) * 100 // LAMPORTS
        past, recent, quick = (tape.before(self.slot - n) for n in (96, 24, 6))
        if (past and recent and quick and tape.state[2] >= 24 * LAMPORTS
                and past * 10800 <= price * BASIS <= past * 18000
                and recent * 10300 <= price * BASIS <= recent * 11500
                and price * BASIS <= quick * 10800 and price * BASIS >= top * 9800):
            return "rise", broad[2] * 100 + (short[0] - short[1]) * 100 // LAMPORTS
        return "", 0

    def confirmation(self, mint, label):
        tape = self.tapes[mint]
        price = spot(tape.state)
        armed = self.arms.get(mint)
        if armed is None or armed[0] != label or self.slot - armed[1] > 24:
            self.arms[mint] = (label, self.slot, price)
            return False
        _, at, anchor = armed
        if not anchor * 9900 <= price * BASIS <= anchor * 10400:
            self.arms.pop(mint, None)
            return False
        return self.slot - at >= 2 and self.demand_ok(tape.flow(at), 2, 2, 150_000_000, 60, 65)

    def add_signal(self, mint, value):
        plan, tape = self.plans[mint], self.tapes[mint]
        if (plan.style == "coverage" or plan.leave or plan.waiting or plan.buy_fills >= 4
                or plan.buy_tries >= 6 or self.slot < plan.retry_at
                or self.slot - plan.last_add < 10 or plan.principal >= CAMPAIGN_CAP
                or plan.profit(value) * BASIS < plan.debits * 600
                or not self.eligible(tape, 22 * LAMPORTS)):
            return False
        price = spot(tape.state)
        flow = tape.flow(self.slot - 24)
        if not self.demand_ok(flow, 4, 3, max(350_000_000, tape.state[2] // 180), 65, 45):
            return False
        top_at, top, low_at, low = tape.swing(self.slot, 120)
        earlier = tape.before(self.slot - 8)
        dip = (top and low and self.slot - top_at >= 4 and self.slot - low_at <= 24
               and top * 8600 <= price * BASIS <= top * 9700
               and low * 10150 <= price * BASIS <= low * 10600
               and low * BASIS >= plan.reference * 10300)
        push = (earlier and price * BASIS >= plan.reference * 11000
                and earlier * 10050 <= price * BASIS <= earlier * 10800
                and price * BASIS >= top * 9800)
        return bool((dip or push) and self.confirmation(mint, "add-" + str(plan.buy_fills)))

    def coverage_due(self):
        if self.elapsed < 1500:
            return 0
        return min(COVERAGE_TARGET, 4 + (self.elapsed - 1500) * 22 // 12900)

    def coverage_signal(self, tape):
        stage = 2 if self.elapsed >= 14400 else (1 if self.elapsed >= 7200 else 0)
        if not self.eligible(tape, (5, 3, 2)[stage] * LAMPORTS, (48, 24, 12)[stage]):
            return False
        flow = tape.flow(self.slot - 48)
        if not self.demand_ok(flow, (4, 3, 2)[stage], (3, 2, 2)[stage],
                              (180_000_000, 100_000_000, 50_000_000)[stage],
                              (65, 60, 55)[stage], (48, 60, 75)[stage]):
            return False
        old, price = tape.before(self.slot - 24), spot(tape.state)
        return bool(old and old * (10000, 9850, 9650)[stage] <= price * BASIS <= old * 11200)

    def prospective_count(self):
        pending_count = set()
        for mint in self.occupied() - self.counted:
            plan = self.plans.get(mint)
            if plan and plan.principal >= TRIP_FLOOR:
                pending_count.add(mint)
            elif plan and plan.waiting in self.inflight:
                intent = self.inflight[plan.waiting]
                if intent[1] == "buy" and intent[2] >= TRIP_FLOOR:
                    pending_count.add(mint)
        return len(self.counted) + len(pending_count)

    def ticket(self, mint, style, adding=False):
        curve = self.curve(mint)
        plan = self.plans.get(mint)
        outstanding = sum(row[2] if row[1] == "buy" else 0 for row in self.inflight.values())
        committed = outstanding + sum(p[1] for p in self.positions.values())
        reserved = outstanding + len(self.inflight) * self.network
        target = 20_000_000 if style == "coverage" else (600_000_000 if adding else 550_000_000)
        minimum = 14_000_000 if style == "coverage" else 150_000_000
        campaign_room = CAMPAIGN_CAP - (plan.principal if adding else 0)
        budget = min(target, curve[2] * self.depth_bps // BASIS, campaign_room,
                     self.exposure_cap - committed,
                     self.cash - reserved - self.cash_buffer - (len(self.occupied()) + 4) * self.network)
        if budget < minimum:
            return 0
        rates = self.fee_rates(mint)
        paid, unwind = buy_preview(budget, curve, rates, self.network)
        # Permit honest fee stress while bounding fixed-cost and curve friction.
        fee_allowance = 2 * sum(rates)
        allowed_drag = min(900, fee_allowance + (300 if style == "coverage" else 170))
        if paid < minimum or paid > budget or (paid + self.network - unwind) * BASIS > paid * allowed_drag:
            return 0
        return budget

    def order(self, mint, direction, amount, reason, tolerance):
        self.order_number += 1
        identity = "csp-" + str(self.order_number)
        result = {"side": direction, "client_id": identity, "mint": mint,
                  "max_slippage_bps": tolerance}
        result["quote_lamports" if direction == "buy" else "token_amount"] = str(amount)
        self.inflight[identity] = (mint, direction, amount, reason, spot(self.tapes[mint].state))
        self.plans[mint].waiting = identity
        self.arms.pop(mint, None)
        if direction == "buy":
            self.plans[mint].buy_tries += 1
            self.buy_orders += 1
        return result

    def liquid_quantity(self, mint):
        held = self.positions[mint][0]
        q, t, liquid, _ = self.curve(mint)
        safe = liquid * 98 // 100
        if min(q, t, safe) <= 0 or q * held // (t + held) <= safe:
            return held
        return max(1, min(held, safe * t // max(1, q - safe)))

    def decisions(self, batch):
        active = self.ingest(batch)
        worth = {mint: sell_value(p[0], self.curve(mint), self.fee_rates(mint), self.network)
                 for mint, p in self.positions.items()}
        equity = self.cash + sum(worth.values())
        self.high_water = max(self.high_water, equity)
        dd = (self.high_water - equity) * BASIS // max(1, self.high_water)
        if dd >= FLATTEN_DD_BPS or equity * 100 <= self.initial * 70:
            self.frozen = True
        orders = []
        for mint in sorted(self.positions):
            plan, tape = self.plans.get(mint), self.tapes.get(mint)
            if plan is None or tape is None:
                continue
            unit = worth[mint] * PRICE_SCALE // self.positions[mint][0]
            plan.peak_unit = max(plan.peak_unit, unit)
            gain = plan.profit(worth[mint]) * BASIS // max(1, plan.debits)
            coverage = plan.style == "coverage"
            if gain >= 2000 and not coverage:
                plan.trail = True
            if gain >= 6000:
                plan.trail_width = min(plan.trail_width, 1200)
            held_for = self.slot - plan.started
            reason = ""
            if self.frozen:
                reason = "portfolio"
            elif gain <= (-650 if coverage else -1500):
                reason = "stop"
            elif tape.creator_exit >= plan.started or self.slot - tape.large_exit <= 8:
                reason = "supply"
            elif gain >= (1200 if coverage else 10000):
                reason = "take"
            elif plan.trail and unit * BASIS <= plan.peak_unit * (BASIS - plan.trail_width):
                reason = "trail"
            elif self.slot - tape.last_slot >= (24 if coverage else 180):
                reason = "stale"
            elif coverage and held_for >= (10 if self.elapsed >= 14400 else 16):
                reason = "coverage"
            elif not coverage and (held_for >= 1200 or held_for >= 200 and gain < 500):
                reason = "timeout"
            elif self.elapsed >= 21200:
                reason = "window"
            if reason and (not plan.leave or reason in ("portfolio", "stop", "supply")):
                plan.leave = reason
            if plan.leave and not tape.ended and not plan.waiting and self.slot >= plan.retry_at:
                if len(orders) < self.batch_cap:
                    urgent = plan.leave in ("portfolio", "stop", "supply")
                    tolerance = min(8000, (3500 if urgent else 1800) + plan.sell_errors * 1000)
                    orders.append(self.order(mint, "sell", self.liquid_quantity(mint), plan.leave, tolerance))
        if self.frozen or dd >= PAUSE_DD_BPS or len(orders) >= self.batch_cap or self.elapsed >= 21000:
            return orders
        behind = self.prospective_count() < self.coverage_due()
        candidates = []
        for mint in sorted(active - self.occupied()):
            old, tape = self.plans.get(mint), self.tapes[mint]
            if old:
                if old.closed_at >= 0:
                    if (old.style == "coverage" or old.generation >= 2 or old.profit() <= 0
                            or self.slot - old.closed_at < 160):
                        continue
                elif old.principal or old.buy_tries >= 2 or self.slot < old.retry_at:
                    continue
            label, strength = self.entry_signal(tape)
            if label:
                if self.confirmation(mint, label):
                    candidates.append((0, -strength, mint, label))
            else:
                self.arms.pop(mint, None)
                if behind and mint not in self.counted and self.coverage_signal(tape):
                    flow = tape.flow(self.slot - 48)
                    candidates.append((2, -flow[2] * 100 - (flow[0] - flow[1]) // 10_000_000, mint, "coverage"))
        for mint in sorted(active.intersection(self.positions)):
            if self.add_signal(mint, worth[mint]):
                candidates.append((1, -self.plans[mint].profit(worth[mint]), mint, "add"))
        new_buys = 0
        for priority, _, mint, style in sorted(candidates):
            if len(orders) >= self.batch_cap or new_buys >= 2 or self.buy_orders >= 360:
                break
            adding = style == "add"
            occupied = self.occupied()
            if not adding and (len(occupied) >= self.position_cap or len(self.bought_mints) >= 160):
                continue
            if not adding and style != "coverage" and behind and self.position_cap > 1:
                if len(occupied) >= self.position_cap - 1:
                    continue
            if style == "coverage":
                if self.prospective_count() >= self.coverage_due():
                    continue
                if any(self.plans[m].style == "coverage" for m in occupied if m in self.plans):
                    continue
                marked_coverage = self.coverage_cash + sum(worth.get(m, 0) for m in occupied
                    if m in self.plans and self.plans[m].style == "coverage")
                if marked_coverage <= -100_000_000:
                    continue
            budget = self.ticket(mint, style, adding)
            if not budget:
                continue
            if not adding:
                old = self.plans.get(mint)
                generation = old.generation + 1 if old and old.closed_at >= 0 else 1
                if old is None or old.closed_at >= 0:
                    self.plans[mint] = PositionPlan(style, generation)
                elif not old.principal:
                    # A failed opening may later qualify for a different lane.
                    # Retain its fees/attempts while applying the new exit rules.
                    old.style = style
            orders.append(self.order(mint, "buy", budget, "add" if adding else style, 450))
            new_buys += 1
        return orders


def serve():
    trader = None
    for raw_line in sys.stdin.buffer:
        message = json.loads(raw_line)
        kind = message.get("type")
        if kind == "hello":
            if trader is not None:
                raise ValueError("Repeated greeting")
            trader = PyramidTrader(message)
        elif kind == "batch":
            if trader is None:
                raise ValueError("Missing greeting")
            reply = dict(type="reply", seq=message["seq"], orders=trader.decisions(message))
            sys.stdout.write(json.dumps(reply, ensure_ascii=True, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            return
        else:
            raise ValueError("Unknown replay message type")
    raise EOFError("Expected replay completion")


if __name__ == "__main__":
    serve()
