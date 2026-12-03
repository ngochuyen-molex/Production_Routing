# Operation layouts as they are in SAP (plant 1901)

Source: Snowflake `PLKO` / `PLAS` / `PLPO` / `CRHD`, queried 2026-12-03. Only active routings:
status 4, no deletion flag, not `TRIAL` in the name, and no `ZP04` operation (ZP04 = trial
routing, user 2026-12-03). Rows = the SAP operation overview, top to bottom (row 0 = first line).

**Sub-operations** (`SOp`, e.g. `0020 / 0010` the mold / die) are `PLPO` rows whose `SUMNR` = the
node (`PLNKN`) of their parent operation. They are **not** in `PLAS`, so a query that reaches
operations only through `PLAS` does not see them (today's `data/routing.py` and
`data/operation_values.py`). Example: routing M0527605/9 has nodes 49 (0005), 50 (0010), 51 (0020),
**52 (0020/0010, `SUMNR` = 51)**, 53 (0030), 54 (0040); node 52 is only found through `SUMNR`.

**Checked against SAP** (every row: operation, SOp, work center, control key, base qty, text):
`5052760589` GrC 9 (A.5) and `5034810099` GrC 19 (A.3). The empty lines at the bottom of the SAP
screen (`0050`, `0060` ... with base qty 1) are entry lines, not operations.

The group prefix is the department in practice: `M` molding, `S` stamping, `P` plating, `A`
assembly. `I` is a sixth group (machines `ID`, `IS`, `IOM`, cable `OSR` / `OASR`): department not
confirmed, ask the IE.

## 1. The 5 layouts in the code, and how many routings have that exact shape

| Layout | Row 0 | Row 1 | Row 2 | Row 3 | Row 4 | Row 5 | Routings with this shape |
|---|---|---|---|---|---|---|---|
| **AS** | 0010 PPQM XQA | 0020 PP01 machine | 0030 PP94 `AS_PKGA` | | | | 3,199 (A) |
| **PLT** | 0010 PPQM XQA | 0020 PP01 machine | 0030 PP94 `OPMINS` | | | | 404 (P) |
| **STP** | 0005 PP07 TMC | 0010 PPQM XQA | 0020 PP01 machine | 0020/0010 PPSB die | 0030 PP94 `OOOMINS` | | 454 (S) |
| **MD** | 0005 PP07 TMC | 0010 PPQM XQA | 0020 PP01 machine | 0020/0010 PPSB mold | 0030 PP94 `OMINS` | | 3,567 (M) |
| **MD_SORTING** | 0005 PP07 TMC | 0010 PPQM XQA | 0020 PP01 machine | 0020/0010 PPSB mold | 0030 PP96 `YMHI-n` | 0040 PP94 `OMINS` | 811 (M) |

Inside one shape the structure is fixed: same operation numbers, control keys and rows. Only the
packing work center varies a little (`OMINS` / `OMMINS`, `OOOMINS` / `OOOOMINS`). Detailed tables
with an example routing: appendix A.

## 2. Shapes that do NOT fit any of the 5 layouts (ZP04 / trial excluded)

| Group | Shape (control keys, overview order) | Routings | Example (material, routing) | Appendix |
|---|---|---|---|---|
| A | PPQM, MP03 `C_AUTO`, MP03 `C_RN`, MC01 `C_RE`, PP94 | 139 | 5013750390, A0137503/59 | B.1 |
| A | PPQM, MC01 `F...` / `F_HF` / `C_MANUAL`, PP94 | 74 | 5039600696, A0396006/16 | B.2 |
| A | PP07, PPQM, MP03 `C_PCIE` + SOp PPSB, MC01 `C_PCIE-E`, PP94 | 68 | 2164871149, A1648711/17 | B.3 |
| A | PPQM, MP03 `C_AUTO`, MP03 `C_RN`, MP03 `C_FN`, MC01 `C_RFE`, PP94 | 8 | 2179580084, A1795800/9 | B.4 |
| A | PPQM, AP03 `C_AUTO1`, PP01, PP94 | 7 | 5053260620, A0532606/7 | B.5 |
| A | PP07, PPQM, PP01 `IOM` + SOp PPSB, PP94 | 7 | 5054176017, A0541760/3 | B.6 |
| M | PPQM, MC01 `HANARL`, PP94 | 73 | 5047535179, M0475351/55 | B.7 |
| M | PPQM, PP01 (assembly machine), PP94 `AS_PKGA` | 4 | 5016451090, M0164510/2 | = AS shape under an M group |
| M | PPQM, (no 0020) 0030 MC01 YMHI, PP94 | 3 | 5047531159, M0475311/77 | odd: no 0020 |
| I | PPQM, PP01 `OSR...`, PP94 `OMDPK35` | 96 | 2029131537, I0291317/70 | B.8 (AS shape) |
| I | PP07, PPQM, PP01 `ID` / `IS` / `IOM` + SOp PPSB, PP94 `OOMINS` | 92 | 2029131096, I0291310/88 | B.9 (MD shape) |
| I | PPQM, MC01 `OSRPKE` / `OASR`, PP94 `OMDPK35` | 86 | 2029130533, I0291311/63 | B.10 |
| 5 | PPQM, PP01, PP94 `AS_PKGA` | 3 | 5015680637, 51009015/2 | = AS shape, numeric group |

Smaller ones (1-2 routings each) left out: 25 x MP03 + MC04, MP03 + 2 SOps, MP03 + MC04.

## 3. Answers

- **Only 5 routing types?** For the robot's departments the 5 layouts cover the main shape of
  each (8,435 routings). Outside them: about 300 assembly routings in 6 variants (B.1-B.6), MC01
  molding (73), and the `I` group (~270, whose shapes look like AS / MD plus one MC01 variant).
- **Is each type's layout consistent?** Yes: inside one shape every routing has the same operation
  numbers, control keys and rows (e.g. stamping always 0005 PP07, 0010 PPQM, 0020 PP01,
  0020/0010 PPSB, 0030 PP94). Differences are between shapes, not inside one.
- **The check (built 2026-12-03, `layouts/select.check_layout_fit`):** the whole overview is
  compared row by row with the layout's template in `layouts/catalog.py`: row count, operation /
  sub-operation number, control key, `TMC` on 0005, `XQA` on 0010, `YMHI...` on the sorting row and
  a known packing work center on the final row (AS `AS_PKGA`; PLT `OPMINS`; STP `OOOMINS` /
  `OOOOMINS`; MD `OMINS` / `OMMINS`; MD_SORTING `OMINS`). Machine and tool may be any work center
  (Create replaces them); Change also needs the row's Resource on 0020 and its Tool on 0020/0010.
  Any misfit = skip (Create: never copied, also not as COPY_FROM; Change: no SAP call), the whole
  overview goes to the Plan sheet. Rare packing variants (`OAINS` 1 x on AS, `OMINS` 2 x on STP,
  `OOMINS` 5 x / `AS_PKGA` 1 x on MD) are not in the template: those routings are skipped for review.
  Shapes in section 2 never fit and are skipped (decided 2026-12-03: requests only cover the 5 layouts).

## 4. Open (not blocking: these shapes are skipped)

1. Group `I` (ID / IS / IOM machines, OSR / OASR cables): which department? Maybe outdated
   routings; user to ask (2026-12-03).
2. Only if ever needed: assembly variants B.1-B.6 and MC01 molding B.7 - each would need its own
   layout and a rule for which rows get Capacity (B.1 has three production steps).

---

## Appendix A - the 5 layouts, one example each

Columns as in SAP CA02 *Operation Overview*. "Typed" = what the robot types on that row
(Create: work center + values; Change: values only).

### A.1 AS - e.g. material `559171230`, routing `A5591712/99` ("2.0 WtB Dual Conn 559171230-4")

| Row | Op | SOp | Work center | Ctrl | Base qty | Description | Typed |
|---|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION | - |
| 1 | 0020 | | A55917-4 | PP01 | 3,080 | AUTO ASSEMBLY | WC = Resource, BQ = Capacity |
| 2 | 0030 | | AS_PKGA | PP94 | 3,080 | INSP./PACK AND SEND FGA | BQ = Capacity |

### A.2 PLT - e.g. material `1726923061`, routing `P7269230/23` ("PM5-B - 1726923061")

| Row | Op | SOp | Work center | Ctrl | Base qty | Description | Typed |
|---|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION | - |
| 1 | 0020 | | PM5-B | PP01 | 28,986 | PLATING | WC = Resource, BQ = Capacity |
| 2 | 0030 | | OPMINS | PP94 | 28,986 | INSPECTION IN PLATING | BQ = Capacity |

### A.3 STP - e.g. material `5034810099`, routing `S0348100/19` (checked in SAP)

| Row | Op | SOp | Work center | Ctrl | Base qty | Description | Typed |
|---|---|---|---|---|---|---|---|
| 0 | 0005 | | TMC | PP07 | 1 | TOOLROOM SETUP | - |
| 1 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION | - |
| 2 | 0020 | | SB25-1B5 | PP01 | 42,000 | STAMPING | WC = Resource; Details: BQ, cavity, ME, MU |
| 3 | 0020 | 0010 | D503481C | PPSB | 42,000 | DK503481#04-503481 DIE | WC = Tool; Details: WC text, BQ, cavity, ME, MU |
| 4 | 0030 | | OOOMINS | PP94 | 168,000 | INSPECTION PACK & SEND TO WH | BQ = Capacity x Cavity |

Second example: material `2048436008`, routing `S0484360/28` (SD25-1A6, die D204843F) - same rows.

### A.4 MD - e.g. material `559171200`, routing `M5591712/99` ("MF50-01 - L55917#4 - MOLD")

| Row | Op | SOp | Work center | Ctrl | Base qty | Description | Typed |
|---|---|---|---|---|---|---|---|
| 0 | 0005 | | TMC | PP07 | 1 | TOOLROOM SETUP | - |
| 1 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION | - |
| 2 | 0020 | | MF50-01 | PP01 | 346 | MOLDING INJECTION | WC = Resource; Details: machine name, BQ, cavity, ME, MU, setup 1 |
| 3 | 0020 | 0010 | L55917#4 | PPSB | 346 | MJ-55917-D (Expanse die 12P~40P) | WC = Tool; Details: WC text, BQ, cavity, ME, MU |
| 4 | 0030 | | OMINS | PP94 | 2,769 | INSPECTION PACK & SEND TO WH | BQ = Capacity x Cavity |

### A.5 MD_SORTING - e.g. material `5052760589`, routing `M0527605/9` (checked in SAP)

| Row | Op | SOp | Work center | Ctrl | Base qty | Description | Typed |
|---|---|---|---|---|---|---|---|
| 0 | 0005 | | TMC | PP07 | 1 | TOOLROOM SETUP | - |
| 1 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION | - |
| 2 | 0020 | | MF15-17 | PP01 | 837 | MF15-5S-2000i15A | WC = Resource; Details: machine name, BQ, cavity, ME, MU, setup 1 |
| 3 | 0020 | 0010 | L505276A | PPSB | 837 | MJ-505276-NS#1 | WC = Tool; Details: WC text, BQ, cavity, ME, MU |
| 4 | 0030 | | YMHI-1 | PP96 | 100,000 | MOLDING SANKOL-HARNAL M/C | WC = Sorting; BQ = Sorting capacity |
| 5 | 0040 | | OMINS | PP94 | 6,696 | INSPECTION PACK & SEND TO WH | BQ = Capacity x Cavity |

Second example: material `5047421108`, routing `M0474211/82` (MF15-09, mold L504742E, YMHI-3).

## Appendix B - shapes without a layout yet, one example each

### B.1 Assembly Hi-Fix cable (C_AUTO, 2 MP03 + MC01) - 139 routings - e.g. material `5013750390`, routing `A0137503/59`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 1 | 0020 | | C_AUTO | MP03 | 844 | Hifix Automation line OPC |
| 2 | 0030 | | C_RN | MP03 | 844 | Hifix Roundness line OPC |
| 3 | 0040 | | C_RE | MC01 | 844 | Hifix confirm round OPC |
| 4 | 0050 | | AS_PKG | PP94 | 844 | ASSY packing manual |

Some have `C_FN` / `C_FE` (flatness) at 0030 / 0040 instead of `C_RN` / `C_RE`.

### B.2 Assembly manual (one MC01 step) - 74 routings - e.g. material `5039600696`, routing `A0396006/16`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 1 | 0020 | | F503960E | MC01 | 2,160 | ASSEMBLY production 503960 OPC |
| 2 | 0030 | | AS_PKG | PP94 | 2,160 | ASSY PACKING MANUAL |

Work centers at 0020: `F...` (41), `F_HF` (16), `C_MANUAL` (9). Same rows as AS, but MC01 and `AS_PKG`.

### B.3 Assembly PCIE cable (with a mold) - 68 routings - e.g. material `2164871149`, routing `A1648711/17`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0005 | | TMC | PP07 | 1 | TOOLROOM SETUP |
| 1 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 2 | 0020 | | C_PCIE | MP03 | 20 | ASSEMBLY manual line PCIE cable 1 |
| 3 | 0020 | 0010 | L216487A | PPSB | 20 | Mold 2201580000_ASM-MCIO 8X |
| 4 | 0030 | | C_PCIE-E | MC01 | 40 | ASSEMBLY manual line PCIE cable END |
| 5 | 0040 | | AS_PKG | PP94 | 40 | ASSY packing manual |

### B.4 Assembly Hi-Fix both ends (C_AUTO, 3 MP03 + MC01) - 8 routings - e.g. material `2179580084`, routing `A1795800/9`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 1 | 0020 | | C_AUTO | MP03 | 600 | Hifix Automation line OPC |
| 2 | 0030 | | C_RN | MP03 | 600 | Hifix Roundness line OPC |
| 3 | 0040 | | C_FN | MP03 | 600 | Hifix Flatness line OPC |
| 4 | 0050 | | C_RFE | MC01 | 600 | Hifix confirm round flatness OPC |
| 5 | 0060 | | AS_PKG | PP94 | 600 | ASSY packing manual |

### B.5 Assembly with automation cutting (AP03) - 7 routings - e.g. material `5053260620`, routing `A0532606/7`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 1 | 0020 | | C_AUTO1 | AP03 | 1,800 | Hifix Automation Cutting |
| 2 | 0030 | | A505087A | PP01 | 1,800 | AUTO ASSEMBLY |
| 3 | 0040 | | AS_PKGA | PP94 | 1,800 | INSP./PACK AND SEND FGA |

### B.6 Assembly group, molding machine with a mold (IOM) - 7 routings - e.g. material `5054176017`, routing `A0541760/3`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0005 | | TMC | PP07 | 1 | TOOLROOM SETUP |
| 1 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 2 | 0020 | | IOM-115 | PP01 | 798 | MOLDING INJECTION |
| 3 | 0020 | 0010 | L505417D | PPSB | 798 | CJ-505417-60 #01 I/M |
| 4 | 0030 | | AS_PKGA | PP94 | 3,192 | INSPECTION PACK & SEND TO WH |

Same rows as MD, but under an `A` group with `AS_PKGA` packing.

### B.7 Molding MC01 (HANARL) - 73 routings - e.g. material `5047535179`, routing `M0475351/55`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 1 | 0020 | | HANARL | MC01 | 300,000 | MOLDING SANKOL M/C |
| 2 | 0030 | | OMINS | PP94 | 300,000 | INSPECTION PACK & SEND TO WH |

### B.8 Group I, cable (AS shape) - 96 routings - e.g. material `2029131537`, routing `I0291317/70`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 1 | 0020 | | OSR8E | PP01 | 829 | RE-MELTING&INSPECTION&AIRLEAK CHECK OPC |
| 2 | 0030 | | OMDPK35 | PP94 | 829 | SEND FGA |

### B.9 Group I, molding (MD shape) - 92 routings - e.g. material `2029131096`, routing `I0291310/88`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0005 | | TMC | PP07 | 1 | TOOLROOM SETUP |
| 1 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 2 | 0020 | | ID-08 | PP01 | 120 | MOLDING INJECTION |
| 3 | 0020 | 0010 | L206981A | PPSB | 120 | CJ-206981-02#1 |
| 4 | 0030 | | OOMINS | PP94 | 960 | INSPECTION PACK & SEND TO WH |

### B.10 Group I, cable packing (MC01) - 86 routings - e.g. material `2029130533`, routing `I0291311/63`

| Row | Op | SOp | Work center | Ctrl | Base qty | Description |
|---|---|---|---|---|---|---|
| 0 | 0010 | | XQA | PPQM | 1 | SETUP INSPECTION |
| 1 | 0020 | | OSRPKE | MC01 | 585 | LENGTH CHECK & PACKING OPC |
| 2 | 0030 | | OMDPK35 | PP94 | 585 | SEND FGA |
