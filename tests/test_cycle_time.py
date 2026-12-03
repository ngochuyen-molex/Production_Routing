"""mlxIdealCycleTime: add_tpm output pinned before the formula moved to opc/cycle_time.py."""
import pandas as pd

from routing.opc import add_tpm
from routing.opc.cycle_time import ideal_cycle_times
from routing.opc.tpm_common import OUTPUT_COLUMNS

EFFICIENCY = {"MN15-17": 0.9, "PS1": 0.8}
UTILIZATION = {"MN15-17": 0.95, "PS1": 0.7}


def tpm_input():
    rows = [
        # Material, Dept, Resource, Tool, Capacity, Capacity(Pcs/hr), Tool Cavity, Efficiency, Utilization
        ("M1", "MD", "MN15-17", "T1", 720, None, 8, 0.975, 0.85),    # Excel efficiency
        ("M2", "MD", "MN15-17", "T2", 720, None, 8, 0, None),        # efficiency 0 -> lookup 0.9
        ("M3", "AS", "AS1", "", None, 100, None, None, 0.8),         # Pcs/hr: no cavity
        ("M4", "STP", "PS1", "T3", 50, None, 4, 0.5, 0.5),           # tool -> lookup 0.8 x 0.7
        ("M5", "PLT", "PL1", "", 60, None, None, 0.9, 0.5),          # no tool -> Excel values
    ]
    df = pd.DataFrame(rows, columns=["Material", "Dept", "Resource", "Tool", "Capacity", "Capacity(Pcs/hr)",
                                     "Tool Cavity", "Efficiency", "Utilization"])
    return df.assign(**{"group counter": "1", "Priority": 1, "Sorting/ Lubricant": "",
                        "Sorting/ Lubricant Capacity": None})


def test_add_tpm_cycle_time_unchanged(monkeypatch):
    monkeypatch.setattr(add_tpm, "load_efficiency_lookup", lambda: (EFFICIENCY, UTILIZATION))
    request_df = add_tpm.build_normal_requests(tpm_input(), pd.DataFrame(columns=OUTPUT_COLUMNS))[0]
    got = request_df.set_index("Name")
    assert got["mlxIdealCycleTime"].to_dict() == {"M1": 5616, "M2": 5184, "M3": 80, "M4": 112, "M5": 27}
    assert got["FinalEfficiency"].to_dict() == {"M1": 0.975, "M2": 0.9, "M3": 1, "M4": 0.8, "M5": 0.9}
    assert got["FinalUtilization"].to_dict() == {"M1": 1, "M2": 1, "M3": 0.8, "M4": 0.7, "M5": 0.5}


def test_ideal_cycle_times_for_single_values():
    s = lambda *v: pd.Series(v, dtype="Float64")
    cycle, eff, util = ideal_cycle_times(
        dept=pd.Series(["MD", "AS"]), tool=pd.Series(["T1", ""]), capacity=s(837, 100),
        capacity_multiplier=s(8, 1), efficiency=s(0.975, None), utilization=s(0.85, 0.8),
        resource_efficiency=s(None, None), resource_utilization=s(None, None))
    assert list(cycle.round()) == [6529, 80]
    assert list(eff) == [0.975, 1] and list(util) == [1, 0.8]
