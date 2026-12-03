"""mlxIdealCycleTime per Dept, shared by opc/add_tpm (upload file) and the routing Change output.

All arguments are pandas Series with the same index. capacity_multiplier = tool cavity for a
Shot/H capacity, 1 for Pcs/H. resource_efficiency / _utilization = efficiency file lookup by resource.
"""
import pandas as pd


def ideal_cycle_times(dept, tool, capacity, capacity_multiplier, efficiency, utilization,
                      resource_efficiency, resource_utilization):
    """(cycle time, final efficiency, final utilization), not rounded; NA for an unknown Dept."""
    # MLD: use the Excel efficiency, then the resource lookup, then 1.
    mld_efficiency = efficiency.mask(efficiency.eq(0)).fillna(resource_efficiency).fillna(1)
    mld_cycle_time = capacity * capacity_multiplier * mld_efficiency

    # AS: Capacity × Excel Utilization.
    as_utilization = utilization.fillna(resource_utilization).fillna(1)
    as_cycle_time = capacity * capacity_multiplier * as_utilization

    # STP/PLT:
    # Tool exists -> Efficiency and Utilization from lookup file.
    # Tool blank -> Efficiency and Utilization from Excel input.
    stp_plt_efficiency = efficiency.fillna(1).where(tool == "", resource_efficiency.fillna(1))
    stp_plt_utilization = utilization.fillna(1).where(tool == "", resource_utilization.fillna(1))
    stp_plt_cycle_time = capacity * capacity_multiplier * stp_plt_efficiency * stp_plt_utilization

    index = dept.index
    cycle_time = (pd.Series(pd.NA, index=index, dtype="Float64")
                  .mask(dept == "MD", mld_cycle_time).mask(dept == "AS", as_cycle_time)
                  .mask(dept.isin(["STP", "PLT"]), stp_plt_cycle_time))
    final_efficiency = (pd.Series(pd.NA, index=index, dtype="Float64")
                        .mask(dept == "MD", mld_efficiency).mask(dept == "AS", 1)
                        .mask(dept.isin(["STP", "PLT"]), stp_plt_efficiency))
    final_utilization = (pd.Series(pd.NA, index=index, dtype="Float64")
                         .mask(dept == "MD", 1).mask(dept == "AS", as_utilization)
                         .mask(dept.isin(["STP", "PLT"]), stp_plt_utilization))
    return cycle_time, final_efficiency, final_utilization
