# Securitization Module: Analysis of the Specification Diagrams

**Source:** seven photos of the spec diagrams:
1. Securitization-Current_Flow (two photos: the full flow with the IDz → DEV → CERT → PROD path, and a close-up with the footnote legend)
2. ILPART VSAM Update With Securitization Accounts (PILN1110)
3. Daily Pool Settlement Report & Pool Settlement Segments Update (PILN1SC2)
4. Monthly Pool Settlement Report (PILN1356)
5. Securitization Repurchase Pool (PILNSP70)
6. Current CA7 Job Setup for Securitization (FUNDING and FULL)

**Conventions in this document**
- Anything not drawn or written on the diagrams is marked **(inferred)**.
- Anything hard to read in the photos is marked **(unclear)** and is listed again in section 9.
- The control-card names are written `D00R305Y` and so on. In the photos the characters after the D may be the letter O (`DOOR305Y`). This is listed in section 9.

---

## 1. Overview

The securitization module is a set of mainframe batch jobs in the ILN (installment loan) system. It handles loans that are sold into, or financed through, a securitization **pool**. In plain language it does five things:

| # | Business outcome | Jobs | What happens |
|---|---|---|---|
| 1 | **Select and sell loans to a pool** (Funding or Full / Final Sale) | PILN1358, PILN1359 | Picks the eligible loan accounts for the pool named in the control card, reports what was selected and not selected, and builds the sale transactions (tran codes 51, 52, 76, 29-254). |
| 2 | **Mark the sold accounts on the loan system** | PILN1232 (Funding) or PILN1231 (Full), then PILN1110 | Writes 29-xxx maintenance transactions (29-003, 29-731, 29-710, 29-007) to ILPEND. The regular PILN1110 job then posts them and updates the ILPART participation file. |
| 3 | **Convert and report the sold accounts** | PILNSP30, PILNSP31 | Builds the converted account file and region reports "after HELOC" and "after securitization" (PILNSP31R001 to R006). |
| 4 | **Settle the pools daily and monthly** | PILN1SC2 (daily), PILN1356 (monthly) | Updates the pool settlement segments (LSOPCF, LSOPHF), produces the pool daily activity, adjustment, exception, history and mismatch reports, and the monthly pool settlement report. |
| 5 | **Repurchase loans out of a pool** | PILNSP70 | For the pool number in control card D00R390I, updates LSOPCF, produces the pool initial-sale repurchase report and writes 29-003 (CONTROL-3) transactions to ILPEND for all eligible loans. PILN1110 then posts them. |

The pool number and run mode are driven by control members. `D00R305Y` gives a production run that produces the transaction file. `D00R305N` gives a report-only test run. These members are changed and promoted to production for each new pool.

### 1.1 What "module" means here

In this document a **module** is a group of batch jobs, programs, files and control cards that together deliver one business function. The **securitization module** is the whole set. It is made up of six **sub-modules**:

| Sub-module | Business function | Jobs | Key programs | Main files touched | Driven by |
|---|---|---|---|---|---|
| **A. Pool Sale: Selection & Sale** | Pick the loans for a pool and book the sale | PILN1100 (backup), PILN1358, PILN1359 | LSBP305I, LSBP310I | ILMAST, LSOPCF, ILBCR, ILDESC, ILICR, ILNAME, LSODPMH, SECACCTS | D00R305Y/N, SECILxxx |
| **B. Account Update: Funding / Full** | Mark the sold accounts with 29-xxx transactions | PILN1232 (Funding) or PILN1231 (Full) | ILZR28 | ILPEND, ILMAST, ILBCR | CRDFUND |
| **C. Conversion & Region Reporting** | Convert the sold accounts and report by region | PILNSP30, PILNSP31 | ILZR10C (+ PILNSP30 program, not named) | CONVERTD.ACCTS, SECUR02.* | – |
| **D. Posting & Participation Update** | Post the transactions to the loan system and update participation | PILN1110 (regular ILN job) | ILN11005 proc, IL603 | ILPEND, SECTRANS, ILPART, ILPA603 | – |
| **E. Pool Settlement** (daily + monthly) | Keep the pool balances and history in step with loan activity | PILN1SC2 (daily), PILN1356 (monthly) | LSBP320, LSBP330, ILZ415, LSBP350 | LSOPCF, LSOPHF, ILPART, ILMAST, LSODPMH | SORT320S, SORT330S, D00R350 |
| **F. Repurchase** | Buy loans back out of a pool | PILNSP70 | LSBP390I, ILZR29 | LSOPCF, ILPEND, ILBCR, ILPART, ILMAST | D00R390I, SRT398A |

How the sub-modules link:
- A → B → C run as one staged chain on the day of a pool sale.
- D (PILN1110) is the shared posting point. It posts the output of A, B and F.
- E settles the result every day and reports it every month.

Grouping the jobs into sub-modules A to F is this document's own structure **(inferred)**. The diagrams name the jobs but not these groups.

### 1.2 Complete module flow diagram

The diagram below is in Mermaid. It renders in GitHub, GitLab, VS Code (with a Mermaid extension), Confluence and most Markdown viewers. A plain-text version follows it.

```mermaid
flowchart TD
    %% ---------- Deployment ----------
    subgraph DEP["Deployment of control members"]
        IDZ[IDz] -->|DEV deployment| DEV["DEV<br/>D00R305Y / D00R305N"]
        DEV -->|CERT deployment| CERT["CERT<br/>D00R305Y / D00R305N"]
        CERT -->|PROD deployment| PROD["PROD<br/>D00R305Y = prod run<br/>D00R305N = report only"]
        RFC["SECILxxx<br/>(RFC record, CA7 override)"]
    end

    %% ---------- A. Selection & Sale ----------
    subgraph A["A. Pool Sale: Selection and Sale"]
        J1100["PILN1100<br/>ILN VSAM backup"]
        J1358["PILN1358<br/>PGM=LSBP305I<br/>select loans"]
        J1359["PILN1359<br/>PGM=LSBP310I<br/>book sale"]
        R0511[/"Reports 0511 / 0512 / 0513<br/>+ email"/]
        R0514[/"Reports 0514 / 0515"/]
        SECTRANS[("SECTRANS<br/>tran 51, 52, 76, 29-254")]
        ACCTLIST[("ILN35901.ACCTLIST")]
        LSP305I[("LSF305I / LST305I / LSP305I<br/>(empty if D00R305N)")]
    end

    %% ---------- B. Funding / Full ----------
    subgraph B["B. Account Update"]
        CRDFUND[\"CRDFUND<br/>RUN TYPE, CONTROL3,<br/>BOR FROM/TO"\]
        J1232["PILN1232 (FUNDING)<br/>PGM=ILZR28"]
        J1231["PILN1231 (FULL)<br/>program not shown"]
        COPX["PILNCOPx<br/>(unexplained)"]
    end

    %% ---------- C. Conversion & reporting ----------
    subgraph C["C. Conversion and Region Reporting"]
        JSP30["PILNSP30<br/>build conversion files"]
        CONV[("SECUR02.CARDO<br/>CONVERTD.ACCTS<br/>SECUR02.REPORT1")]
        JSP31["PILNSP31<br/>PGM=ILZR10C"]
        RSP31[/"PILNSP31R001-R006<br/>After-HELOC / After-Secur<br/>region reports"/]
    end

    %% ---------- F. Repurchase ----------
    subgraph F["F. Repurchase"]
        C390[\"D00R390I<br/>pool to repurchase"\]
        JSP70["PILNSP70<br/>LSBP390I → SORT(SRT398A)<br/>→ VASASST → ILZR29"]
        R0517[/"Report 0517<br/>Pool Init Sale Repurchase"/]
    end

    %% ---------- D. Posting ----------
    ILPEND[("ILPEND VSAM<br/>29-003, 29-731, 29-710, 29-007*")]
    subgraph D["D. Posting and Participation Update"]
        J1110["PILN1110<br/>PROC ILN11005 / PGM IL603"]
        ILPART[("ILPART VSAM")]
        ILPA603[("IL603.ILPA603")]
        R0064[/"PILN100/110 D0064, D0065, D0068"/]
    end

    %% ---------- E. Settlement ----------
    subgraph E["E. Pool Settlement"]
        JSC2["PILN1SC2 (daily)<br/>SORT → VASASST → LSBP320<br/>→ SORT → VASASST → LSBP330 → ILZ415"]
        RSC2[/"Reports P00, P01, P02, P23,<br/>P30, 0415 mismatch"/]
        J1356["PILN1356 (monthly)<br/>PGM=LSBP350"]
        R0550[/"Report 0550<br/>Pool Settlement Rpt PL 2"/]
    end

    LSOPCF[("LSOPCF VSAM<br/>pool control")]
    LSOPHF[("LSOPHF VSAM<br/>pool history")]

    %% ---------- Flow ----------
    PROD --> J1358
    RFC --> J1358
    J1100 -. wait .-> J1358
    J1358 --> R0511
    J1358 --> LSP305I --> J1359
    J1358 --> J1359
    J1359 --> R0514
    J1359 --> SECTRANS
    J1359 --> ACCTLIST
    J1359 --> J1232
    COPX -. wait .-> J1231
    COPX -. wait .-> J1232
    CRDFUND --> J1232
    ACCTLIST --> J1232
    J1232 --> ILPEND
    J1231 -.-> ILPEND
    J1232 --> JSP30
    J1231 --> JSP30
    ACCTLIST --> JSP30
    JSP30 --> CONV --> JSP31
    JSP30 --> JSP31
    JSP31 --> RSP31
    JSP31 -. "?PILNSP31<br/>(holds 1110 while queued)" .-> J1110

    C390 --> JSP70
    JSP70 --> R0517
    JSP70 --> ILPEND
    JSP70 <--> LSOPCF

    SECTRANS --> J1110
    ILPEND --> J1110
    J1110 <--> ILPART
    J1110 --> R0064
    J1110 --> ILPA603 --> JSC2

    JSC2 <--> LSOPCF
    JSC2 <--> LSOPHF
    ILPART --> JSC2
    JSC2 --> RSC2
    LSOPCF <--> J1356
    J1356 --> R0550
    LSOPCF --> J1358
    LSOPCF --> J1359
```

**Plain-text version**

```
  IDz ─DEV─► D00R305Y/N ─CERT─► D00R305Y/N ─PROD─► D00R305Y/N ──┐      SECILxxx (RFC, CA7 override)
                                                                 ▼          │
 ┌─ A. SELECTION & SALE ─────────────────────────────────────────────────────▼───────────────┐
 │ PILN1100 (backup) ┄wait┄► PILN1358 [LSBP305I] ──► rpt 0511/0512/0513 + email              │
 │                              │  └─► LSF305I / LST305I / LSP305I (empty if D00R305N)       │
 │                              ▼                                                            │
 │                           PILN1359 [LSBP310I] ──► rpt 0514/0515                           │
 │                              │  ├─► SECTRANS (51,52,76,29-254) ───────────────┐           │
 │                              │  └─► ILN35901.ACCTLIST ──┐                     │           │
 └──────────────────────────────┼──────────────────────────┼─────────────────────┼───────────┘
 ┌─ B. ACCOUNT UPDATE ──────────▼──────────────────────────▼──┐                  │
 │  FUNDING: PILN1232 [ILZR28] + CRDFUND   │ FULL: PILN1231    │                  │
 │  (both wait for PILNCOPx)  ──► ILPEND (29-003/731/710/007*) ─┼───────┐          │
 └─────────────────────────────┬──────────────────────────────┘        │          │
 ┌─ C. CONVERSION & REPORTING ─▼──────────────────────────────┐        │          │
 │  PILNSP30 ──► SECUR02.CARDO / CONVERTD.ACCTS / REPORT1     │        │          │
 │     ▼                                                       │        │          │
 │  PILNSP31 [ILZR10C] ──► PILNSP31R001…R006                   │        │          │
 └─────┬───────────────────────────────────────────────────────┘        │          │
       ┆ ?PILNSP31 (PILN1110 held while SP31 queued)                    │          │
 ┌─ D. POSTING ▼────────────────────────────────────────────────────────▼──────────▼─┐
 │  PILN1110 [ILN11005 / IL603] ◄── ILPEND + SECTRANS                                │
 │     ├─► ILPART (updated)   ├─► rpt D0064/D0065/D0068   └─► IL603.ILPA603 ──┐      │
 └────────────────────────────────────────────────────────────────────────────┼──────┘
        ▲ ILPEND (29-003 CONTROL3)                                             ▼
 ┌─ F. REPURCHASE ───────────────┐      ┌─ E. POOL SETTLEMENT ─────────────────────────┐
 │ D00R390I ─► PILNSP70          │      │ PILN1SC2 daily: SORT►VASASST►LSBP320►SORT►    │
 │  LSBP390I►SORT►VASASST►ILZR29 │      │   VASASST►LSBP330►ILZ415                      │
 │  ─► rpt 0517, LSOPCF update   │      │   ─► rpt P00/P01/P02/P23/P30/0415             │
 └───────────────────────────────┘      │   updates LSOPCF, LSOPHF                      │
                                        │ PILN1356 monthly [LSBP350] + D00R350          │
                                        │   LSOPCF + LSODPMH ─► rpt 0550                │
                                        └───────────────────────────────────────────────┘
```

Some links in the diagram are inferred: the PILNCOPx wait for PILN1232, PILN1231 writing to ILPEND, and CONVERTD.ACCTS feeding PILNSP31. See section 9.

---

## 2. Job map

### 2.1 Run order: Securitization Final Sale (from the flow diagram)

```
 PILN1100 (ILN VSAM backup, regular job)
     ┆ (wait)
 PILN1358  PGM=LSBP305I   select loans for the pool   ── email + reports 0511/0512/0513
     │
 PILN1359  PGM=LSBP310I   sell loans, build SECTRANS  ── reports 0514/0515, tran 51/52/76/29-254
     │                                                   └─► SECTRANS ─► PILN1110
 PILN1232  PGM=ILZR28     29-xxx trans to ILPEND      ── 29-003/29-731/29-710/29-007*
     │                                                   └─► ILPEND ─► PILN1110
 PILNSP30                 build SECUR02/CONVERTD files
     │
 PILNSP31  PGM=ILZR10C    region reports R001–R006
     ┆ (negative dependency)
 PILN1110  PROC=ILN11005  regular ILN posting; IL603 updates ILPART ─► ILPA603 ─► PILN1SC2
```

Separate jobs:
- **PILN1SC2** (PROC ILNSC201): daily pool settlement. It reads the ILPA603 file that PILN1110 creates.
- **PILN1356** (PGM=LSBP350): monthly pool settlement report.
- **PILNSP70**: securitization repurchase pool. It feeds ILPEND, which PILN1110 posts.

### 2.2 CA7 job setup (diagram 6)

| Step | FUNDING | FULL | CA7 note on the diagram |
|---|---|---|---|
| 1 | PILN1100 | PILN1100 | PROD job. Regular job in the ILN flow. Takes a backup of the ILN VSAM files. |
| 2 | PILN1358 | PILN1358 | PROD job. Scheduled/staged by the OPS Support Team in CA7 on the day of implementation. Waits for PILN1100. **[Manual Setup]** |
| 3 | PILN1359 | PILN1359 | PROD job. Scheduled/staged by OPS Support on the day of implementation. Waits for PILN1358. **[Manual Setup]** |
| 4 | **PILN1232** | **PILN1231** | PROD job. Scheduled/staged by OPS Support on the day of implementation. Waits for **PILNCOPx**. **[Manual Setup]** |
| 5 | PILNSP30 | PILNSP30 | PROD job. Scheduled/staged by OPS Support on the day of implementation. Waits for PILN1232. **[Manual Setup]** |
| 6 | PILNSP31 | PILNSP31 | PROD job. Scheduled/staged by OPS Support on the day of implementation. Waits for PILNSP30. **[Manual Setup]** |
| 7 | PILN1110 | PILN1110 | PROD job on its regular schedule, with a job requirement of `?PILNSP31`. If PILNSP31 is in the queue, PILN1110 will not run. |

**Arrow types on the CA7 diagram:**
- Green dashed (PILN1100 → PILN1358): a wait on a regular job.
- Solid black (PILN1358 → … → PILNSP31): job-to-job triggers or requirements in the staged chain.
- Blue dashed (PILNSP31 → PILN1110): the `?` negative requirement. PILN1110 is held while PILNSP31 is still queued.

**The only difference between FUNDING and FULL is step 4.** FUNDING runs PILN1232 and FULL runs PILN1231. Step 4 waits for PILNCOPx, not for PILN1359. Step 5 says "Wait for PILN1232" in both columns, although FULL runs PILN1231 at step 4. See section 9.

The schedules of PILN1SC2, PILN1356 and PILNSP70 are not on the CA7 diagram. From their titles, PILN1SC2 runs daily and PILN1356 runs monthly **(inferred)**. PILNSP70 runs on request for a repurchase **(inferred)**.

---

## 3. Programs

| Program | Job / step | Inputs | Outputs | Role |
|---|---|---|---|---|
| **ILN11005** (PROC) | PILN1110 | ILN files | (see IL603) | Regular ILN posting procedure. Only the IL603 step is drawn. The steps before and after it are shown as "……". |
| **IL603** | PILN1110, step JS0050.PS0020 | ILN FILES, ILPART | ILPART (updated), reports PILN100D0064, PILN110D0064, PILN100D0065, PILN110D0065, PILN100D0068, dataset PMNTILN.ISSSXDZZ.IL603.ILPA603 | Updates the ILPART VSAM file with securitization accounts. Writes the participation extract ILPA603 for PILN1SC2. |
| **LSBP305I** | PILN1358 | LSOPCF (VASASST backup taken), ILBCR, ILDESC, ILICR, ILMAST, ILNAME, LSODPMH, PMNTILN.SSSSORZZ.SECACCTS(+0) ("Account Number Migrated to Production"), D00R305Y/N | PMNTILN.ISSSXDZZ.LSBP305I.LSF305I, .LST305I, .LSP305I, reports PILN100M0511/0512/0513, email | Selects the loans for the securitization pool. |
| **LSBP310I** | PILN1359 | PMNTILN.ISSSXDZZ.LSBP305I.LSP305I, ILMAST, LSOPCF (VASASST backup taken) | PMNTILN.ISSSXDZZ.ILN35901.ACCTLIST, PMNTILN.SSSSORZZ.LSBP310I.SECTRANS (tran codes 51, 52, 76, 29-254), reports PILN100M0514/0515 | Books the sale of the selected loans to the pool and produces the sale transactions for PILN1110. |
| **ILZR28** | PILN1232 | CRDFUND, ILN35901.ACCTLIST, ILMAST, ILBCR | ILPEND (tran codes 29-003, 29-731, 29-710, 29-007*). A VASASST backup of ILPEND is taken. | Creates the account maintenance transactions for the sold accounts. |
| **ILZR10C** | PILNSP31 | PILNSP30 outputs. CONVERTD.ACCTS is the one shown feeding it **(inferred from the arrow)**. | PILNSP31R001 to R006 | Region reports after HELOC and after securitization. |
| *(not named)* | PILNSP30 | ILN35901.ACCTLIST, ILMAST, PILN1232 completion | PMNTILN.SSSSXMZZ.SECUR02.CARDO, PMNTILN.SSSSXDZZ.CONVERTD.ACCTS, PMNTILN.SSSSXMZZ.SECUR02.REPORT1 | Builds the conversion card file, the converted accounts and a report. The program name is not shown. |
| **LSBP320** | PILN1SC2 | PMNTILN.ISSSXDZZ.IL603S.ILPA603 (sorted), LSOPCF, ILPART | LSOPCF (updated), PMNTILN.SSSSODZZ.LSBP320.LSPT320, reports PILN100D0P00/P01/P02/P23 | Daily pool settlement segment update on LSOPCF. |
| **LSBP330** | PILN1SC2 | PMNTILN.ISSSXDZZ.LSBP320S.LSPT320 (sorted), LSOPHF | LSOPHF (updated), report PILN100D0P30 | Pool history file update. |
| **ILZ415** | PILN1SC2 (last step) | ILMAST, ILPART | Report PILN100D0415 (Securitization Mismatch) | Reconciles master and participation files. |
| **LSBP350** | PILN1356 | D00R350, LSOPCF, LSODPMH | LSOPCF (the arrow points both ways), report PILN100M0550 | Monthly pool settlement report, part 2 ("PL 2"). |
| **LSBP390I** | PILNSP70 | D00R390I, LSOPCF, ILBCR, ILPART | LSOPCF (updated), PMNTILN.ISSSXDZZ.LSBP390I.LSP390I, report PILN100M0517 | Selects the loans in the pool to repurchase. |
| **ILZR29** | PILNSP70 | PMNTILN.ISSSXDZZ.ILZR29.ACCTLIST, ILMAST, ILBCR | ILPEND (29-003, CONTROL3) | Writes the repurchase CONTROL-3 transactions for PILN1110. |
| **VASASST** | PILN1SC2 (×2), PILNSP70; also the "VASASST BACKUP" labels in PILN1358/1359/1232 | A VSAM file | Backup dataset (RESART01/RESART02) | VSAM backup utility taken before a step updates the file. It makes restart possible. |
| **SORT** | PILN1SC2 (×2), PILNSP70 | SORT320S + ILPA603; SORT330S + LSPT320; SRT398A + LSP390I | IL603S.ILPA603; LSBP320S.LSPT320; ILZR29.ACCTLIST | Sorts or reformats the files between steps. |

Most program steps on the PILN1SC2 diagram show step names in small print, such as JS0010.PS0010. Only the IL603 step name (JS0050.PS0020) is legible.

---

## 4. Files and datasets

### 4.1 VSAM files

| File | Written / updated by | Read by | Notes |
|---|---|---|---|
| **LSOPCF** | LSBP320 (PILN1SC2), LSBP390I (PILNSP70), LSBP350 (PILN1356, both-way arrow) | LSBP305I (PILN1358), LSBP310I (PILN1359) | Pool control file **(inferred name)**. VASASST backups are taken in PILN1358, PILN1359 and PILN1SC2. The PILNSP70 note says "This VSAM file is updated in the Job." |
| **ILBCR** | – | LSBP305I, ILZR28 (PILN1232), LSBP390I, ILZR29 | |
| **ILPART** | IL603 (PILN1110) | LSBP320, ILZ415 (PILN1SC2), LSBP390I (PILNSP70) | Loan participation file. Its update is the subject of diagram 2. |
| **ILMAST** | – (posted by the regular ILN flow) | LSBP305I, LSBP310I, ILZR28, PILNSP30, ILZ415, ILZR29 | Loan master. |
| **ILPEND** | ILZR28 (PILN1232), ILZR29 (PILNSP70) | PILN1110 | Pending transactions file. The CRDFUND note says "All transactions are updated to ILPEND VSAM File." A VASASST backup is taken before the update. |
| **LSODPMH** | – | LSBP305I (PILN1358), LSBP350 (PILN1356) | |
| **LSOPHF** | LSBP330 (PILN1SC2) | LSBP330 | Pool history file **(inferred from the 530 report title)**. A VASASST backup is taken first. |
| **ILDESC, ILICR, ILNAME** | – | LSBP305I (PILN1358) | Shown in one stacked cylinder with ILBCR, ILMAST and LSODPMH. |
| **ILN FILES** | – | IL603 (PILN1110) | A generic label on diagram 2. |

### 4.2 PMNTILN sequential datasets

| Dataset | Created by | Used by | Notes |
|---|---|---|---|
| PMNTILN.SSSSORZZ.SECACCTS(+0) | Outside the module **(inferred)** | PILN1358 | "Account Number Migrated to Production". A GDG. |
| PMNTILN.ISSSXDZZ.LSBP305I.LSF305I | PILN1358 | Not shown | **Purple:** created empty when the run uses D00R305N. |
| PMNTILN.ISSSXDZZ.LSBP305I.LST305I | PILN1358 | Not shown | |
| PMNTILN.ISSSXDZZ.LSBP305I.LSP305I | PILN1358 | PILN1359 | **Purple:** created empty with D00R305N. |
| PMNTILN.ISSSXDZZ.ILN35901.ACCTLIST | PILN1359 | PILN1232, PILNSP30 | |
| PMNTILN.SSSSORZZ.LSBP310I.SECTRANS | PILN1359 | PILN1110 | Tran codes 51, 52, 76, 29-254. |
| PMNTILN.SSSSXMZZ.SECUR02.CARDO | PILNSP30 | Not shown | |
| PMNTILN.SSSSXDZZ.CONVERTD.ACCTS | PILNSP30 | PILNSP31 **(inferred)** | |
| PMNTILN.SSSSXMZZ.SECUR02.REPORT1 | PILNSP30 | Not shown | |
| PMNTILN.ISSSXDZZ.IL603.ILPA603 | IL603 (PILN1110) | SORT in PILN1SC2 | |
| PMNTILN.ISSSXDZZ.IL603S.ILPA603 | SORT (PILN1SC2) | LSBP320 | |
| PMNTILN.BSANXDZZ.RESART02(+1) | VASASST (PILN1SC2) | Restart **(inferred)** | LSOPCF backup. |
| PMNTILN.SSSSODZZ.LSBP320.LSPT320 | LSBP320 | SORT (SORT330S) | |
| PMNTILN.ISSSXDZZ.LSBP320S.LSPT320 | SORT | LSBP330 | |
| PMNTILN.WSANXDZZ.RESART01 | VASASST (PILN1SC2: LSOPHF backup; PILNSP70: ILPEND backup) | Restart **(inferred)** | The same name appears on both diagrams. |
| PMNTILN.ISSSXDZZ.LSBP390I.LSP390I | LSBP390I (PILNSP70) | SORT (SRT398A) | |
| PMNTILN.ISSSXDZZ.ILZR29.ACCTLIST | SORT (PILNSP70) | ILZR29 | |

---

## 5. Control cards

| Card | Used by | Purpose (from the diagram notes) |
|---|---|---|
| **D00R305Y** | PILN1358 (and the Final Sale chain) | Holds the control information for the securitization jobs, including the **POOL number**. **Production run: produces the transaction file.** For each new pool the member is updated and moved to production. |
| **D00R305N** | Same | Same layout. **Test run in report-only mode.** The purple datasets (LSF305I, LSP305I) are created empty, so no sale transactions flow on. |
| **SECILxxx** | PILN1358 | PILN1358 is scheduled on the day of the securitization run. It is changed by a manual override in CA7 to use the latest SECILxxx control card implemented as part of the securitization RFC record. |
| **CRDFUND** | PILN1232 (ILZR28) | Inputs **RUN TYPE, CONTROL3, BOR FROM CODE, BOR TO CODE**. RUN TYPE defaults to `X`. RUN TYPE `S` gets special processing (not described). The CONTROL3 value is used to create **transaction 29-003**. If BOR FROM and BOR TO codes are supplied, **transaction 29-007\*** is created using the BOR TO code. Otherwise 29-007 is not created. All transactions are written to ILPEND. |
| **D00R390I** | PILNSP70 (LSBP390I) | Set up to give the **pool number to be repurchased**. |
| **D00R350** | PILN1356 (LSBP350) | Parameters for the monthly pool settlement report. Content not described. |
| **SRT398A** | PILNSP70 SORT | Sort control. Turns LSP390I into ILZR29.ACCTLIST. |
| **SORT320S** | PILN1SC2 first SORT | Sort control. Turns ILPA603 into IL603S.ILPA603. |
| **SORT330S** | PILN1SC2 second SORT | Sort control. Turns LSPT320 into LSBP320S.LSPT320. |

"BOR" probably means borrower or branch-of-record code **(inferred)**. The diagram does not expand it.

---

## 6. Transaction codes and reports

### 6.1 Transaction codes

| Code | Created by | Lands in | Meaning shown / inferred |
|---|---|---|---|
| 51 | PILN1359 (LSBP310I) | SECTRANS → PILN1110 | Sale transaction. The detail is not on the diagram. |
| 52 | PILN1359 | SECTRANS | Not described. |
| 76 | PILN1359 | SECTRANS | Not described. |
| 29-254 | PILN1359 | SECTRANS | Account maintenance. The value is **(unclear)** and could read 29-194. |
| 29-003 | PILN1232 (ILZR28) via CRDFUND CONTROL3; PILNSP70 (ILZR29) | ILPEND → PILN1110 | Updates the **CONTROL-3** value on the account. In PILNSP70 it is applied to all eligible loan accounts for the repurchase. |
| 29-731 | PILN1232 | ILPEND | Not described. |
| 29-710 | PILN1232 | ILPEND | Not described. |
| 29-007\* | PILN1232 | ILPEND | Created only when CRDFUND has BOR FROM/TO codes. It uses the BOR TO code. |

### 6.2 Reports

Sub-titles are printed in very small type. Where marked **(unclear)**, the LSxxxx report number is a best reading.

| Report | Job / program | Title |
|---|---|---|
| PILN100M0511 | PILN1358 / LSBP305I | LS0560 **(unclear)**. SCTZ Loan Selection. |
| PILN100M0512 | PILN1358 / LSBP305I | LS0567 **(unclear)**. Loans Not Selected. |
| PILN100M0513 | PILN1358 / LSBP305I | LS0568 **(unclear)**. SCTZ Loan Summary Sale. |
| PILN100M0514 | PILN1359 / LSBP310I | LS0580 **(unclear)**. Sold Loan Detail. |
| PILN100M0515 | PILN1359 / LSBP310I | LS0581 **(unclear)**. Sold Loans Asset Sch(edule). |
| PILN100M0517 | PILNSP70 / LSBP390I | 585. Pool Init Sale Repurchase. |
| PILN100M0550 | PILN1356 / LSBP350 | 550. Pool Settlement Rpt PL 2. |
| PILN100D0P00 | PILN1SC2 / LSBP320 | 500. Pool Daily Activity Rpt. |
| PILN100D0P01 | PILN1SC2 / LSBP320 | 501. Securitized Loan Adj Trans. |
| PILN100D0P02 | PILN1SC2 / LSBP320 | 502. Securitized Loan Pool Part Excp. |
| PILN100D0P23 | PILN1SC2 / LSBP320 | 523. Pool Participation Unapplied Trn. |
| PILN100D0P30 | PILN1SC2 / LSBP330 | 530. Pool History File Update Rpt. |
| PILN100D0415 | PILN1SC2 / ILZ415 | Securitization Mismatch. |
| PILN100D0064, PILN110D0064, PILN100D0065, PILN110D0065, PILN100D0068 | PILN1110 / IL603 | Not titled on the diagram. The first one is partly hidden by the mouse pointer. |
| PILNSP31R001 | PILNSP31 / ILZR10C | After-HELOC Regn Tot 120 |
| PILNSP31R002 | PILNSP31 | After-HELOC Regn Det 120 |
| PILNSP31R003 | PILNSP31 | After-HELOC Regn Summary |
| PILNSP31R004 | PILNSP31 | After-Secur Regn Tot |
| PILNSP31R005 | PILNSP31 | After-Secur Regn Det |
| PILNSP31R006 | PILNSP31 | After-Secur Regn Summary |
| Email (@ icon) | PILN1358 | A notification is sent. The recipient and content are not shown. |

The PILN100M reports (M) are tied to monthly or ad-hoc runs, and the PILN100D reports (D) to daily runs **(inferred from the naming)**.

---

## 7. Deployment path

```
IDz ──DEV DEPLOYMENT──► [DEV: D00R305Y, D00R305N] ──CERT DEPLOYMENT──► [CERT: D00R305Y, D00R305N] ──PROD DEPLOYMENT──► [PROD: D00R305Y, D00R305N] ──► PILN1358
```

- The control members are edited in **IDz** (IBM Developer for z) and promoted DEV → CERT → PROD. Both the Y and N members exist in each environment.
- A line from the PROD members runs into PILN1358. The production run reads the promoted member.
- The footnote says that for each new pool these members are updated and moved to production, because the pool number is part of the member.
- The SECILxxx card for PILN1358 is implemented through a **securitization RFC record**. OPS then applies it with a CA7 manual override.

---

## 8. End-to-end sequences

### 8.1 Final Sale (FULL) run

1. **Prepare.** Update D00R305Y/N with the new pool number in IDz and promote DEV → CERT → PROD. Implement the SECILxxx card under the RFC. *(Optional: a D00R305N report-only run first, to review reports 0511 to 0515 without creating transactions. This is inferred practice.)*
2. **PILN1100** (regular) backs up the ILN VSAM files.
3. **PILN1358** (staged by OPS, CA7 override to the latest SECILxxx) runs LSBP305I. It reads the master, customer and pool files and SECACCTS(+0), backs up LSOPCF, and writes LSF305I, LST305I and LSP305I. It produces 0511 (selected), 0512 (not selected) and 0513 (summary sale), and sends an email.
4. **PILN1359** runs LSBP310I on LSP305I with ILMAST and LSOPCF. It writes ILN35901.ACCTLIST and the SECTRANS file (51, 52, 76, 29-254), and produces 0514 (sold loan detail) and 0515 (asset schedule).
5. **PILN1231** (FULL column of CA7) runs after PILNCOPx. The flow diagram shows PILN1232/ILZR28 at this point. It writes 29-xxx transactions to ILPEND, after a VASASST backup. What PILN1231 does differently is not shown.
6. **PILNSP30** reads ACCTLIST and ILMAST, and writes SECUR02.CARDO, CONVERTD.ACCTS and SECUR02.REPORT1.
7. **PILNSP31** runs ILZR10C and produces region reports R001 to R006.
8. **PILN1110** runs on its regular schedule once PILNSP31 has left the queue. It posts SECTRANS and ILPEND. IL603 updates ILPART with the securitization accounts and writes ILPA603.
9. **PILN1SC2** (daily) sorts ILPA603 and updates LSOPCF through LSBP320 (reports P00, P01, P02, P23). It then updates LSOPHF through LSBP330 (report P30) and runs the ILZ415 mismatch check (report 0415).
10. **PILN1356** (month end) runs LSBP350 with D00R350, LSOPCF and LSODPMH and produces report 0550.

### 8.2 Funding run

Same as 8.1 except at step 5: **PILN1232** (PGM=ILZR28) runs with the CRDFUND card.
- RUN TYPE `X` (default) or `S` (special processing).
- CONTROL3 → 29-003 transaction.
- BOR FROM/TO codes → 29-007 transaction (only when supplied).
- 29-731 and 29-710 are also produced.
- All are written to ILPEND and posted by PILN1110.

CRDFUND probably stands for "credit funding", the funding-type transfer of loans to the pool **(inferred)**.

### 8.3 Repurchase (PILNSP70)

1. Set D00R390I to the pool number to repurchase.
2. LSBP390I reads LSOPCF, ILBCR and ILPART. It updates LSOPCF, writes LSP390I and produces report 0517 (Pool Init Sale Repurchase).
3. SORT (SRT398A) turns LSP390I into ILZR29.ACCTLIST.
4. VASASST backs up ILPEND to WSANXDZZ.RESART01.
5. ILZR29 reads ACCTLIST, ILMAST and ILBCR and writes 29-003 (CONTROL3) transactions to ILPEND for all eligible loans.
6. PILN1110 posts them.

---

## 9. Open questions and unclear items

1. **PILN1231 vs PILN1232.** The CA7 FULL column shows PILN1231. The Final Sale flow diagram shows PILN1232 (PGM=ILZR28). Which program does PILN1231 run, and what does it do differently?
2. **"Wait for PILNCOPx".** Step 4 waits for PILNCOPx rather than PILN1359. What is PILNCOPx (a copy job?), and does it sit between PILN1359 and step 4? It does not appear on any flow diagram.
3. **FULL step 5 dependency.** The note says "Wait for PILN1232" in the FULL row as well, although FULL runs PILN1231. Is this a copy-paste error on the diagram?
4. **Control-card spelling.** Is it `D00R305Y` (zeros) or `DOOR305Y` (letter O)? The same question applies to D00R390I and D00R350.
5. **Tran code 29-254.** It may read 29-194 in the photo.
6. **Report sub-numbers** for 0511 to 0515 (LS0560, LS0567, LS0568, LS0580, LS0581) are best readings of blurred text.
7. **Meaning of tran codes** 51, 52, 76, 29-254, 29-731 and 29-710 is not given.
8. **RUN TYPE `S`.** What is the "special processing"?
9. **PILNSP30 program name** is not shown. Its consumer of SECUR02.CARDO and SECUR02.REPORT1 is not shown either.
10. **Schedules** of PILN1SC2, PILN1356 and PILNSP70 are not on the CA7 diagram. Daily, monthly and on request are inferred from the titles.
11. **Steps of PILN1110** other than IL603 are drawn as "……". The titles of reports PILN100D0064 to PILN100D0068 are not given.
12. **Email from PILN1358.** The recipient and content are unknown.
13. **LSF305I and LST305I.** Their consumers are not shown.
14. **PILN1SC2 step names** (JSxxxx.PSxxxx under each PGM) are too small to read.
15. **LSOPCF in PILN1356.** The arrow is drawn both ways. It is not clear whether LSBP350 updates LSOPCF or only reads it.
16. The top of the close-up flow photo is cropped. A box above PILN1359 is cut off. The full photo confirms it is PILN1358.
