# PPDP project overview

## Basic Information

- Paper type: FCS Research Article, with separate ISCA and IPDPS drafts
- Field: computer architecture and vector arithmetic accelerators
- Working title: PPDP: Packed Posit Decoder Projections with Quality-Matched Format Comparisons
- Output language: English primary version and Chinese companion version
- Output format: LaTeX and PDF in the companion paper repository
- Current stage: bilingual FCS manuscript revision

## Research Objective

PPDP streams packed weights for decoder projections through a bounded queue and reuses them across input vectors. The Posit path widens weights to Posit32 for ordered accumulation and exchanges activations and results in IEEE binary32. In the shared-memory prototype, the host submits projections through memory-mapped commands. Ara runs the programmable RVV baseline.

## Current Deliverable

The manuscript uses matched IEEE engines to distinguish the effects of packing, scheduling, and arithmetic format. It reports same-clock RTL cycles, first-layer task quality, and placement-based energy estimates with their respective measurement boundaries.
