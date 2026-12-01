"""Reproducible figure for the portfolio README."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter


def plot(cal, grid, tariff, path):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.1), layout="constrained")
    a, b = axes
    a.plot(cal.risk_band, cal.predicted_rate, "o-", color="#186663", label="Прогноз")
    a.plot(cal.risk_band, cal.observed_rate, "s--", color="#993d25", label="Списания SBA")
    a.set(xlabel="Группа риска, от низкого к высокому", ylabel="Доля за 24 месяца",
          title="Калибровка на поздних выдачах", xticks=range(1,6))
    a.set_ylim(bottom=0)
    a.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    a.legend(frameon=False)
    for scenario, label, color in [
        ("base", "База", "#186663"),
        ("funding_up", "Дороже фондирование", "#993d25"),
        ("earlier_stop", "Платежи прекращаются раньше", "#625087")]:
        g = grid[grid.scenario == scenario]
        b.plot(g.pd24_scenario, g.min_nominal_tariff, "o-", color=color, label=label, markersize=4)
    b.axhline(tariff, color="#555555", linestyle=":", label="Тариф договора")
    b.set(xlabel="Сценарная вероятность события за 24 месяца", ylabel="Годовой номинальный тариф",
          title="Безубыточный тариф лизинга")
    b.set_xticks([0, .05, .10, .15, .20])
    b.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    b.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    b.legend(fontsize=8, frameon=False)
    for ax in axes:
        ax.spines[["top","right"]].set_visible(False)
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)
