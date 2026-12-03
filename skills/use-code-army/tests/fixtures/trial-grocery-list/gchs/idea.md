# Architecture general description: trial-grocery-list

## System purpose

A shared grocery list for a household of four [idea]. Everyone adds items from their phone during the week, and whoever is at the shop ticks them off as they go [idea].

## Goals

- One list shared by the four members of the household [idea].
- Each member adds items from their own phone during the week [idea].
- Whoever is at the shop ticks items off as they go [idea].
- Preference: the app suggests items the household buys every week ("I'd like") [idea]. The suggestions are not needed in the first version; they come later [H6].
- The app does not need to show who added or ticked an item ("no names") [H7].

## Constraints

- Must: the list has to keep working in the store, where reception is bad [idea].
- Never: no monthly fee for hosting ("I don't want to pay a monthly fee for hosting") [idea]. A free tier of a cloud service is acceptable [H3].
- The household's phones are a mix of platforms, and a web app is fine; distribution through an app store is not required [H4].
- Members get into the list with one shared code, not a personal sign-in each [H7].

## Hard architecture choices

None stated [idea], [H3], [H4], [H5], [H6], [H7]. The human chose a kind of hosting (a free cloud tier) [H3], a kind of client (a web app) [H4] and a kind of access (a shared code) [H7], but named no particular service, framework, library or algorithm.

## Soft architecture choices

- Hosting on a free cloud tier [H3]. Leaves open: which service, and which of its features hold the shared list.
- A web app used on mixed phones [H4]. Leaves open: how it is installed or opened on the phones and how it keeps working offline.
- When two people change the same item while offline, the latest change wins [H5]. Leaves open: how "latest" is determined and at what granularity a change applies.
- Weekly suggestions come from counting past buys, in a later version [H6]. Leaves open: what counts as a buy, how many past weeks are counted, and what makes an item a suggestion.
- Access by one shared code, with no names on items [H7]. Leaves open: how the code is created, shared and entered.

## Scale

One household of four people sharing one list [idea]. Items are added during the week, and ticked off during a shop [idea]. No growth beyond the household is stated [idea].

## Deployment

- Client: a web app on the household's phones, which are a mix of platforms; no app store [H4].
- Shared backend: a free tier of a cloud service [H3], so no monthly hosting fee [idea].
- The client must keep working in the store with bad reception [idea].

## External integrations

- A cloud service, used on its free tier, through which the phones share the list [H3]; the service is not named.
- No app store [H4]. No personal sign-in, so no identity provider is called for [H7].
- No other integrations stated [idea].

## Critical trade-offs

- No hosting cost versus running on a vendor's free tier: settled toward a free cloud tier [H3], [idea].
- Offline use versus consistency of concurrent edits: offline use is required [idea], and a conflicting edit may be overwritten because the latest change wins [H5].
- Web app versus native app: settled toward a web app for mixed phones [H4].
- Shared code versus personal sign-in: settled toward one shared code with no names [H7], so edits are not attributed to a person.
- Suggestions now versus later: deferred to a later version, by counting past buys [H6].

## Open points

- Interpretation: "keep working in the store" [idea] is read as the web app [H4] holding a local copy of the list on each phone, accepting adds and tick-offs without a connection and syncing with the free cloud tier [H3] when the connection returns. The human did not state the mechanism.
- Interpretation: counting past buys [H6] needs a record of past purchases; whether the first version must already keep ticked items with their dates, so that later suggestions have data to count, is not stated.
- Interpretation: with one shared code and no names [H7], anyone who has the code can read and change the list; the human did not state whether that is acceptable beyond choosing the shared code.
- [H1], [H2] and [H8] are about how the questions were presented and recorded, not about the system, and are not used as architecture intent.
