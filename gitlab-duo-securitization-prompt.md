# GitLab Duo prompt: SECURITIZATION module specification

How to use: open GitLab Duo Chat (agent) in the ILN/SDD project, fill in or check the values in **PARAMETERS**, and paste everything inside the box below as one message. If Duo stops because the answer is too long, reply `continue from where you stopped`.

````text
You are a mainframe business analyst. Reverse-engineer the ILN SECURITIZATION module from the code and the knowledge base, map it completely, and then write its functional and non-functional specifications.

=== PARAMETERS ===
MODULE NAME: SECURITIZATION
FEATURE ID: not assigned
SDD PROJECT: mandtbank/mtb/enterprise-operations/consumer-loan-servicing/iln/sdd
CODE PROJECT: mandtbank/mtb/enterprise-operations/consumer-loan-servicing/iln/shaw/iln   (branch: <codebase branch>)
KNOWLEDGE BASE: agentic-pipeline/KNOWLEDGE_BASE.md and agentic-pipeline/kb-data/*.csv in the SDD project
CODE FOLDERS: job/ (JCL), procs/ (PROCs), cobol/ (programs), copybooks, ctl/ (control cards, CICS)
OUTPUT FOLDER: specs/modules/SECURITIZATION/
STARTING POINTS (leads from the flow diagrams, confirm each one; find every other job yourself):
  Jobs: PILN1100 (VSAM backup, runs first), PILN1358, PILN1359, PILN1232 (funding run), PILN1231 (full-sale run), PILNSP30, PILNSP31, PILN1110 (shared posting job, step IL603), PILN1SC2 (daily pool settlement), PILN1356 (monthly pool settlement report), PILNSP70 (repurchase), PILNCOPx (named on the CA7 diagram, unknown)
  PROCs: ILN11005, ILNSC201
  Programs: LSBP305I, LSBP310I, ILZR28, ILZR10C, IL603, LSBP320, LSBP330, ILZ415, LSBP350, LSBP390I, ILZR29
  VSAM files: LSOPCF, LSOPHF, ILPEND, ILPART, ILMAST, ILBCR, ILDESC, ILICR, ILNAME, LSODPMH
  Control cards: D00R305Y (production run), D00R305N (report-only run), SECILxxx, CRDFUND, D00R390I, D00R350, SRT398A, SORT320S, SORT330S
  Search terms: SECURITIZATION, SECURITIZ, SECUR, SCTZ, POOL, REPURCHASE, SECTRANS, SECACCTS, plus any name you learn from the confirmed jobs

=== STEP 1: FIND THE MODULE ===
Search the knowledge base and the code (job names, PROC names, PGM= lines, DSN= dataset names, job card names, SYSIN and in-stream data, control card members, comments) for the starting points and the search terms. A job belongs to the module when its code links it to the module: it runs a module program or PROC, or reads or writes a dataset that a module job writes or reads. A comment match alone makes it a candidate only. Record every term, every hit and how each job was found.

=== STEP 2: MAP THE JOBS ===
For every job found: list every step, its PROC (and the PROC's steps), the program or utility it runs, its condition, and every DD with dataset name and DISP. Follow the data chain both ways (who writes what each job reads, who reads what it writes) until no new job is found. Jobs that serve many business areas (for example PILN1110) are shared jobs: map only their steps that process securitization data. Also map feeders (jobs outside the module that write what it reads, every level) and consumers (jobs outside the module that read what it writes).

=== STEP 3: MAP THE PROGRAMS AND SUB-PROGRAMS ===
List every program the jobs run, including in-stream programs (Easytrieve, REXX) and symbolic PGM=&X settled from the PROC or job. For each program, list every program it calls (CALL, CALL in a copybook, LINK, XCTL), level after level, until no new program is found. List utilities (SORT, IDCAMS, IEBGENER, VASASST) with their control cards; they get no specification. Build one module program list: each program once, with all its roles (job program, shared-job step program, sub-program, feeder program).

=== STEP 4: WRITE THE THREE FILES, IN THIS ORDER ===
Use the map from steps 1 to 3. Cover EVERY job and EVERY program in the map, never only one program.

FILE 1: specs/modules/SECURITIZATION/module-map.md
 1. Summary: counts; what the module is (business function, run paths such as funding / full sale and production / report-only, shared-job steps, main outcomes); sub-modules (selection and sale, account update, conversion and reporting, posting, pool settlement, repurchase, or what the code shows); a Mermaid diagram of the whole module (jobs, programs, VSAM files, datasets, control cards, reports; one subgraph per sub-module; dashed arrows for inferred links), then the same diagram as plain text
 2. Job list found: seeds and cross-check (both / seed only / code only / conflict), search terms and hits, job list with how found, candidates not included with reason, module steps in shared jobs
 3. Jobs and steps
 4. Data chain between module jobs
 5. Feeders (every level)
 6. Consumers and outputs (every level)
 7. Programs and utilities
 8. Sub-programs (every level)
 9. Module program list
10. VSAM files and datasets (kind, DD names, writers, readers, copybook, shared master file yes/no)
11. Control cards
12. Reports and e-mails
13. Transaction codes (for example 51, 52, 76, 29-254, 29-003, 29-731, 29-710, 29-007: confirm in the code)
14. Open questions (Q-SECURITIZATION-01 onward)

FILE 2: specs/modules/SECURITIZATION/functional-requirements.md
 1. Purpose: at most three sentences, in business words
 2. Overview processing flow: a table of every job in run order (what it does, programs, reads, writes / hands to next, run option), then one subsection per job with every step
 3. Inputs and outputs: job and step, program, name, kind, direction, organisation and access, operations, dataset, use, evidence (rows for every program)
 4. Data contracts and specs (data catalogue): record (copybook), what it describes, key, length, business-relevant fields with meaning and valid values, written by, read by, which program or module function needs the data
 5. Business rules: decision / validation / calculation / exclusion / limit / run option, the rule in business words, job and program, evidence, requirement id (rules for every program, and rules that span jobs, such as control card values set in one job and tested in another)
 6. Functional requirements: module-level FR-SECURITIZATION-001 onward, then one subsection per program with FR-<PROGRAM>-001 onward. Each has: Requirement ("The program shall ..."), Rule (Given / When / Then / Otherwise), Evidence (path:line), Confidence (confirmed / high / medium / low), and acceptance criteria AC-<PROGRAM>-001-01 onward
 7. Programs and utilities
 8. Sub-programs (caller, called program, mechanism, level)
 9. Module program list (roles, run or called by, status)
10. VSAM files and datasets
11. Job list found (as in the map)
12. Feeders (feeder program, dataset, copybook)
13. Open questions (Q-<PROGRAM>-01 onward, who should answer, evidence)

FILE 3: specs/modules/SECURITIZATION/non-functional-requirements.md
 Part A, module level:
 1. Synopsis: what happens, why, end product
 2. Flow and trace back: first a DETAILED Mermaid flow diagram at step level (one subgraph per job, every step with its PROC and program or utility, sub-programs under their callers, every dataset and VSAM file from the step that writes it to the step that reads it, control cards into steps, reports and e-mails out of steps, feeders and consumers, job order), then the same diagram as plain text, then a trace table (level, component, kind, runs/calls/feeds, role, core logic yes/no, evidence)
 3. Key steps
 4. Module non-functional requirements NFR-SECURITIZATION-001 onward: restart and recovery (VASASST backups, reruns, GDGs), data integrity, dependencies, operability (return codes, abends, reports), volume, security, audit, schedule only if a scheduler definition shows it
 5. Dependencies
 Part B, one section per program in the module program list: build and runtime (folder, AMODE, batch or online), NFR-<PROGRAM>-001 onward, dependencies
 Part C: open questions

=== RULES ===
- Evidence: every row and requirement cites the file and line it comes from (path:line), or the knowledge base row. Comments are hints, not evidence.
- State only what the code or the knowledge base shows. Do not invent names, values or reasons. Mark anything resting on one weak source as "inferred" and add an open question.
- Do not guess a schedule from JCL parameters (TIME=, CLASS=); only a scheduler definition shows when a job runs.
- If something is not found, do not stop: write "Skipped: <short reason>" in that place, add an open question, and continue. Always produce all three files.
- Business words only in requirement text: no COBOL verbs (MOVE, PERFORM) and no paragraph names; field names only in tables and evidence.
- Do not create branches, commits or merge requests. Give each file in full in the chat: its path in bold on its own line, then the whole file in one code block fenced with four backticks. Never shorten a file or write "rest unchanged". If the answer is too long, stop at a clean line and continue in the next reply from that line.
- At the end, give a short summary: jobs found, programs, sub-programs, feeders, consumers, number of FRs and NFRs, open questions, and anything skipped.
````
