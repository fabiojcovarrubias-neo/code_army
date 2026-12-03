# Goals, constraints and architecture choices: trial-grocery-list

A shared grocery list for a household of four, filled from members' phones during the week and ticked off at the shop.

Rendered by intent_run.py from `gchs/goal_model.json`. Edit the goal model and re-render; never edit this file.

## Goals

### Fundamental goals

- **F1** (conjecture: confirm) The household comes home from each shop with the groceries it needed.
- **F2** (conjecture: confirm) Using the list takes the household as little effort as possible.

### Means goals

- **M1** (entailed) Any member can capture a needed item from their own phone whenever they notice it during the week. Serves F1.
- **M2** (conjecture: confirm) The shopper can see, during the shop, which items are still to buy. Serves F1.
- **M3** (entailed) Every member and the shopper work on the same, up-to-date list. Serves M1, M2.
- **M4** (entailed) The list runs on every member's phone, whatever its platform. Serves M1, M2.

### Preferences

- **P1** (stated) The household is reminded of items it buys every week (not needed in the first version). Serves F1.

### Domain assumptions

- **D1** (stated) The household's phones are a mix of platforms.
- **D2** (stated) Mobile reception in the store is bad.
- **D3** (stated) One household of four shares one list; no growth beyond the household is stated.

## Constraints

- **C1** (stated) The list keeps working in the store, where reception is bad, without relying on a connection there. Serves M2.
- **C2** (stated) No monthly fee is paid for hosting; a free tier of a cloud service is acceptable.

## Hard architecture choices

None.

## Soft architecture choices

- **A1** The shared list is hosted on the free tier of a cloud service. Left open: which cloud service; which of its features hold the shared list; what happens if the free tier's limits or terms change. Serves M3, C2.
- **A2** The client is a web app used on the household's mixed-platform phones; distribution through an app store is not required. Left open: how it is installed or opened on the phones; how adds and tick-offs made without a connection are kept on the phone and synced later. Serves M4.
- **A3** When two people change the same item while offline, the latest change wins. Left open: how "latest" is determined; at what granularity a change applies; whether an overwritten change is shown to anyone. Serves M3, C1.
- **A4** Weekly suggestions are derived by counting past buys, in a later version. Left open: what counts as a buy; how many past weeks are counted; what makes an item a suggestion; whether the first version must already record dated buys. Serves P1.
- **A5** Members get into the list with one shared code rather than personal sign-ins, and items carry no names. Left open: how the code is created; how the code is shared and entered; whether the code can be changed if it leaks. Serves F2.

## Wishes found unjustified

None.

## Open questions

- **Q1** Is ticking off meant to show the shopper what remains to buy, or to tell the rest of the household what has been bought (e.g. to avoid double buying)? Alternatives: show the shopper what remains; tell other members what was bought.
- **Q2** Are one shared code and no names chosen for low effort, or to keep members' actions private from each other? Alternatives: low effort for the household; privacy between members; not storing personal data.
- **Q3** Must the first version already keep ticked items with their dates, so that later suggestions have past buys to count? Alternatives: record dated buys from the first version; start recording only when suggestions are built.
- **Q4** Must the shared code be changeable or revocable, for example if it leaks? Alternatives: a fixed code is acceptable for a household list; the code must be changeable or revocable.
- **Q6** Is the shared list mainly meant to make sure nothing needed is forgotten, or to stop two members buying the same thing? Alternatives: nothing needed is forgotten; no duplicate purchases.
