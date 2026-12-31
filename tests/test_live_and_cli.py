from datetime import date
from types import SimpleNamespace

import pytest

from synthetic import walk
from tradebot import live, mt5
from tradebot.bars import write_csv
from tradebot.cli import main
from tradebot.config import Config, RiskConfig, SymbolSpec
from tradebot.risk import Guard
from tradebot.strategy import Signal


class FakeMT5:
    def __init__(self, bars, demo=True):
        self.bars, self.demo, self.placed, self.pos = bars, demo, [], []
        self.cursor = 3000

    def install(self, mp):
        mp.setattr(mt5, "closed_bars", lambda s, tf, n: self.bars[max(0, self.cursor - n):self.cursor])
        mp.setattr(mt5, "equity", lambda: 10000.0)
        mp.setattr(mt5, "spec", lambda s: SymbolSpec())
        mp.setattr(mt5, "value_per_unit", lambda s: 100000.0)
        mp.setattr(mt5, "my_positions", lambda s: self.pos)
        mp.setattr(mt5, "my_orders", lambda s: [])
        mp.setattr(mt5, "place", lambda *a: self.placed.append(a) or 1)
        mp.setattr(mt5, "connect", lambda *a, **k: None)
        mp.setattr(mt5, "shutdown", lambda: None)
        mp.setattr(mt5, "is_demo", lambda: self.demo)
        mp.setattr(mt5, "account_summary", lambda: "fake")
        mp.setattr(mt5, "account_id", lambda: "Fake-1")
        mp.setattr(mt5, "closed_pnl", lambda t: -100.0)


def _runner(tmp_path, monkeypatch, is_live):
    fake = FakeMT5(walk(6000, 2))
    fake.install(monkeypatch)
    r = live.Runner(Config(symbols={"EURUSD": SymbolSpec()}), "EURUSD", "H1", "M5", is_live, tmp_path)
    r.warm_up(3000)
    sig = Signal(fake.bars[3000].time, 1, "market", 1.1000, 1.0980, 1.1060, 1, 1, {"pattern": "pin_bar"})
    monkeypatch.setattr(r.engine, "on_bar", lambda b: sig)
    fake.cursor = 3001
    r.poll()
    return fake


def test_dry_run_never_sends_orders(tmp_path, monkeypatch):
    assert _runner(tmp_path, monkeypatch, is_live=False).placed == []


def test_live_sends_sized_order(tmp_path, monkeypatch):
    fake = _runner(tmp_path, monkeypatch, is_live=True)
    (args,) = fake.placed
    symbol, direction, order, entry, sl, tp, lots = args[:7]
    assert (symbol, direction, order, lots) == ("EURUSD", 1, "market", 0.25)  # 0.5% of 10k = $50 over 20 pips


def test_real_account_refused_by_default(tmp_path, monkeypatch):
    fake = FakeMT5(walk(100, 1), demo=False)
    fake.install(monkeypatch)
    with pytest.raises(SystemExit):
        live.run(Config(), [("EURUSD", "H1", "M5")], live=True, workdir=tmp_path)


def test_cli_backtest_and_compare(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    write_csv(walk(15000, 4), tmp_path / "data" / "EURUSD_M5.csv", 0.00001)
    cfgfile = tmp_path / "c.yaml"
    cfgfile.write_text("symbols:\n  EURUSD: {contract_size: 100000, point: 0.00001}\n"
                       "risk: {max_drawdown_pct: 50, daily_loss_pct: 10, max_cost_r: 0}\n")
    assert main(["--config", str(cfgfile), "backtest", "--symbol", "EURUSD", "--pair", "H1-M5"]) == 0
    assert list((tmp_path / "reports").glob("*_trades.csv"))
    assert main(["--config", str(cfgfile), "backtest", "--symbol", "EURUSD", "--compare"]) == 0
    assert "entry x management comparison" in capsys.readouterr().out
    assert main(["--config", str(cfgfile), "backtest", "--symbol", "GBPUSD"]) == 1  # no contract details


def test_closed_losses_feed_the_streak_pause(tmp_path, monkeypatch):
    fake = FakeMT5(walk(6000, 2))
    fake.install(monkeypatch)
    cfg = Config(symbols={"EURUSD": SymbolSpec()})
    cfg.risk.max_consecutive_losses = 1
    r = live.Runner(cfg, "EURUSD", "H1", "M5", True, tmp_path)
    r.warm_up(3000)
    r.trades["77"] = {"direction": 1, "entry": 1.1, "sl": 1.09, "tp": 1.12, "lots": 0.1, "initial_sl": 1.09,
                      "cost_per_unit": 0.0, "be_done": False, "partial_done": False}
    fake.cursor = 3001
    r.poll()
    assert "77" not in r.trades and r.guard.can_trade(10000) == (False, "losing streak pause")


# ---------------- limits survive a restart (new Guard, same file) ---------------- #

DAY = date(2027, 2, 1)
RISK = dict(risk_pct=2.0, max_risk_pct=2.0, reduced_risk_pct=1.0, daily_loss_pct=4.0, max_drawdown_pct=20.0,
            reduce_risk_drawdown_pct=3.0, drawdown_reference="peak")


def _guard(path, equity):
    return Guard(RiskConfig(**RISK), equity, path)


def test_daily_loss_survives_restart(tmp_path):
    f = tmp_path / "guard.json"
    g = _guard(f, 10000)
    g.new_bar(DAY, 10000)
    g.new_bar(DAY, 9610.5)                    # down $389.50 of the $400 allowed
    g = _guard(f, 9610)
    g.new_bar(DAY, 9610.5)
    assert g.daily_room(9610.5) == pytest.approx(10.5)
    assert g.can_open(9610, 50)[0] is False
    g.new_bar(date(2027, 2, 2), 9610)         # a new day still resets the daily limit
    assert g.daily_room(9610) == pytest.approx(9610 * 0.04)


def test_halt_and_peak_survive_restart(tmp_path):
    f = tmp_path / "guard.json"
    _guard(f, 10000).new_bar(DAY, 7990)
    g = _guard(f, 7990)
    g.new_bar(date(2027, 2, 2), 7990)
    assert g.can_trade(7990) == (False, "max drawdown 20.0% reached")
    assert g.peak == 10000 and g.current_risk_pct(7990) == 1.0


def test_streak_trade_count_and_open_risk_survive_restart(tmp_path):
    f = tmp_path / "guard.json"
    g = _guard(f, 10000)
    g.new_bar(DAY, 10000)
    g.on_open("XAUUSD:5", 200)
    for _ in range(g.r.max_consecutive_losses):
        g.on_close(-1)
    g = _guard(f, 10000)
    g.new_bar(DAY, 10000)
    assert g.open_risk == {"XAUUSD:5": 200} and g.trades_today == 1
    assert g.can_trade(10000) == (False, "losing streak pause")


def test_unreadable_limits_file_refuses_to_start(tmp_path):
    f = tmp_path / "guard.json"
    for bad in ("", "{}", "[]", '{"peak": 1'):
        f.write_text(bad)
        with pytest.raises(RuntimeError, match="saved risk limits"):
            _guard(f, 10000)


def test_live_run_restores_limits(tmp_path, monkeypatch, caplog):
    """The real entry point: a halt from an earlier run is still in force."""
    fake = FakeMT5(walk(6000, 2))
    fake.install(monkeypatch)
    (tmp_path / "logs").mkdir()
    _guard(tmp_path / "logs" / "guard_Fake-1_live.json", 20000).new_bar(DAY, 10000)
    monkeypatch.setattr(live, "make_engine", lambda *a: SimpleNamespace(
        ltf_atr=SimpleNamespace(value=0.001),
        on_bar=lambda b: Signal(b.time, 1, "market", 1.1, 1.098, 1.106, 1, 1, {})))

    def tick(_):
        if fake.cursor >= 3003:
            (tmp_path / "STOP").touch()
        fake.cursor += 1

    monkeypatch.setattr(live.time, "sleep", tick)
    with caplog.at_level("INFO"):
        live.run(Config(symbols={"EURUSD": SymbolSpec()}), [("EURUSD", "H1", "M5")], live=True, workdir=tmp_path)
    assert fake.placed == [] and "STILL HALTED" in caplog.text
    assert "signal skipped: max drawdown" in caplog.text


def test_risk_of_a_trade_closed_while_the_bot_was_off_is_released(tmp_path, monkeypatch):
    fake = FakeMT5(walk(6000, 2))
    fake.install(monkeypatch)
    g = Guard(Config().risk, 10000)
    g.open_risk = {"EURUSD:9": 50.0, "XAUUSD:8": 70.0}
    r = live.Runner(Config(symbols={"EURUSD": SymbolSpec()}), "EURUSD", "H1", "M5", True, tmp_path, g)
    r.warm_up(3000)
    monkeypatch.setattr(r.engine, "on_bar", lambda b: None)
    fake.cursor = 3001
    r.poll()
    assert g.open_risk == {"XAUUSD:8": 70.0} and g.losses_in_row == 1
