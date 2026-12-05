# Literature review — findings and sources

*Delay Propagation in Public Transit: A Longitudinal Study of Schedule
Adherence Using Real-Time Feed Data.* Companion to section 2 of the
proposal (`Proposal #1 - 7.docx`).

This file is the record of what each source actually says. The proposal
only cites them; the paper's introduction and discussion will need the
detail. When a source is added, read or re-checked, update this file
first, then the document.

**Status:** all citations checked for milestone 13 (literature review
finalised, due 28 Oct 2026). Journal
details confirmed on Crossref; claims checked against the abstract or
full text as marked in each entry.

---

## The argument in one page

1. **Reliability matters to ridership.** Schedule adherence is a
   significant determinant of line patronage (Chakrabarti and Giuliano,
   2015), and deviation-based measures track ridership better than
   on-time percentage (Ghasedi et al., 2025). → Why measure signed
   deviation, not a binary on-time threshold.
2. **Reliability below the route level needs costly data.** Stop- and
   segment-level studies used a field sampling survey (Chen et al., 2009)
   or agency AVL and passenger-count records (Song et al., 2025). → The
   gap: can the same structure be recovered from the public feed alone?
3. **Accumulation along a route has been seen before.** In Portland,
   on-time failures became more likely as buses progressed along their
   routes (Strathman and Hopper, 1993); in Beijing, reliability declined
   with a stop's distance from the origin terminal (Chen et al., 2009).
   Both predate public real-time feeds. → H1 is not a new pattern. The
   contribution is measuring *how much signed deviation each stop adds*,
   from public data only.
4. **Public real-time feeds can reconstruct observed service.** A
   retrospective timetable rebuilt from Toronto's real-time feed differed
   substantially from the schedule (Wessel, Allen and Farber, 2017). →
   Precedent for the method.
5. **Riders perceive unreliability, and headway shapes that.** Passengers
   waiting without real-time information perceive their waits as longer
   than they are (Mishalani, McCord and Wirtz, 2006). Perceived deviation
   grows with headway at a diminishing rate (Daskalakis and Stathopoulos,
   2008). → Motivates H2 (stop sequence × headway).
6. **Market context.** Nearly 3,000 US public transit agencies report to
   the NTD (FTA, 2024); one leading analytics vendor reports more than
   190 agency partners worldwide (Swiftly, 2025). → Most agencies have no
   stop-level reliability product.

---

## Source by source

### Chakrabarti & Giuliano (2015) — peer-reviewed

*Does service reliability determine transit patronage? Insights from the
Los Angeles Metro bus system.* Transport Policy 42, 12–20.
https://doi.org/10.1016/j.tranpol.2015.04.006

- **Found:** reliability (schedule adherence) is a significant
  determinant of line patronage, with a stronger effect at the weekday
  peak. *(abstract)*
- **Used for:** reliability is something agencies control that affects
  ridership.
- **Discussion:** the peak effect is a reason to report the
  `tod_block` coefficients, not just control for them.

### Ghasedi, Lee, Bell & Diab (2025) — peer-reviewed

*Measuring transit service reliability at the route level? Exploring the
relationship between reliability measures and ridership.* Journal of
Public Transportation 27, Article 100132.
https://doi.org/10.1016/j.jpubtr.2025.100132

- **Found:** of 22 reliability measures computed from Winnipeg AVL data,
  deviation-based measures related to ridership better than on-time
  performance, and absolute deviation at terminals performed best.
  *(abstract)*
- **Used for:** choosing signed deviation as the outcome.
- **Discussion:** if deviation accumulates toward route ends, our result
  explains *why* terminal deviation is the most informative measure.

### Chen, Yu, Zhang & Guo (2009) — peer-reviewed

*Analyzing urban bus service reliability at the stop, route, and network
levels.* Transportation Research Part A 43(8), 722–734.
https://doi.org/10.1016/j.tra.2009.07.006

- **Found:** reliability analysed at stop, route and network levels for
  Beijing bus lines, from a **sampling survey**. Distance from the origin
  terminal is one of the factors. *(abstract)*
- **Direction** (reliability *declines* with distance): from Sleep et al.
  (2013, Proc. EASTS 9) describing Chen et al., not from the original.
  **Confirm in the full text** before the paper relies on it.
- **Abstract re-checked 23 Nov 2026** (IDEAS/RePEc record): "a high
  correlation between service reliability and route length, headway,
  distance from the stop to the origin terminal, and the provision of
  exclusive bus lanes". It gives no direction. The paper draft therefore
  cites the correlation only, not "declined with distance".
- **Used for:** sub-route reliability needs costly data; prior evidence
  of accumulation.

### Song, Zeng, Khani & Sok (2025) — technical report, not peer-reviewed

*Value of dedicated right-of-way: transit service reliability and user
impacts* (Report No. 2025-01). Minnesota Department of Transportation.
https://www.cts.umn.edu/publications/report/value-of-dedicated-right-of-way-transit-service-reliability-and-user-impacts

- **Found:** segment-level reliability metrics for all Twin Cities route
  segments, from agency AVL and APC data. *(report page)*
- **Used for:** sub-route reliability needs agency-internal data.
- Does not count toward the five peer-reviewed sources.

### Strathman & Hopper (1993) — peer-reviewed

*Empirical analysis of bus transit on-time performance.* Transportation
Research Part A 27(2), 93–100.
https://doi.org/10.1016/0965-8564(93)90065-S

- **Found:** Portland; multinomial logit. On-time failures more likely in
  the PM peak, with longer headways, with more passenger activity, and
  **as buses progress along their routes**. *(abstract only)*
- **Used for:** direct precedent for H1.
- **Discussion:** their headway result bears on H2. Compare its sign
  with our `stop_sequence × headway_s` term.
- Read at least the abstract and conclusion in full before the paper.

### Wessel, Allen & Farber (2017) — peer-reviewed

*Constructing a routable retrospective transit timetable from a real-time
vehicle location feed and GTFS.* Journal of Transport Geography 62,
92–97. https://doi.org/10.1016/j.jtrangeo.2017.04.012

- **Found:** Toronto; observed service rebuilt from the public real-time
  vehicle location feed differed substantially from the schedule.
  *(abstract only)*
- **Used for:** precedent for deriving observed service from a public
  feed.
- **Difference to state in methods:** they used vehicle *positions*; the
  MBTA TripUpdates feed publishes *predictions*, so our observed arrival
  is a proxy (the last prediction before arrival).

### Mishalani, McCord & Wirtz (2006) — peer-reviewed

*Passenger wait time perceptions at bus stops: empirical results and
impact on evaluating real-time bus arrival information.* Journal of
Public Transportation 9(2), 89–106.
https://doi.org/10.5038/2375-0901.9.2.5

- **Found:** passengers at stops **without real-time information**
  perceive their **waiting time** as longer than it was. *(abstract)*
- **Used for:** user insight, so that the reliability gap is felt by
  riders.

### Daskalakis & Stathopoulos (2008) — peer-reviewed

*Users' perceptive evaluation of bus arrival time deviations in
stochastic networks.* Journal of Public Transportation 11(4), 25–38.
https://doi.org/10.5038/2375-0901.11.4.2

- **Found:** perceived deviation ∝ H^(2/5); its rate "is a decaying
  function of H". Riders prefer reliable service over shorter but less
  reliable headways. *(full text)*
- **Used for:** motivation for H2.
- "Reliability may matter most on infrequent lines" is **our
  inference**, not their conclusion. Word it as ours.

### Federal Transit Administration (2024) — government report

*2023 National Transit Summaries and Trends.* U.S. Department of
Transportation.
https://www.transit.dot.gov/ntd/2023-national-transit-summaries-and-trends-ntst
(copy: `National Transit Summaries and Trends.pdf` in this folder)

- **Found:** "Nearly 3,000 public transit agencies provided Annual
  Reports in 2023." *(Executive Summary; checked by hand against the
  PDF)*
- **Used for:** market size in the Executive Summary.

### Swiftly (2025) — company blog

Cath, A. (2025, 8 January). *Innovation in motion: a tour of Swiftly's
product improvements in 2024.*
https://www.goswift.ly/blog/2024-product-innovation

- **Found:** "190+ transit agency partners worldwide".
- **Used for:** commercial products reach a small share of agencies.
- The source does not call Swiftly "the leading vendor". Say "one
  leading vendor".

---

## Do not reintroduce

Draft #6 had six errors, fixed in #7 for milestone 13:

| Was | Problem | Now |
|---|---|---|
| Chen and Song "both depend on AVL and passenger count data supplied by the operating agency" | Chen et al. used a field sampling survey | each source's data named separately |
| Mishalani: "riders overestimate delay when they cannot observe it" | the finding is about perceived **waiting time** without real-time info | reworded |
| Daskalakis: "implying agencies should prioritise reliability on infrequent lines" | that is our inference | stated as ours |
| "whether deviation accumulates along a route is not addressed directly by the studies above" | Strathman & Hopper and Chen et al. both point to it | novelty restated as measurement from public data |
| "roughly 3,000 US transit operators" | source says nearly 3,000 *agencies* | "nearly 3,000 US transit agencies" |
| "the leading vendor … serves around 190 agencies" | source says 190+ partners, and does not say "leading" | "one leading vendor … more than 190 agency partners" |

---

## Methods reference (added for the paper, 23 Nov 2026)

- **Nakagawa, S. and Schielzeth, H. (2013).** A general and simple
  method for obtaining R² from generalized linear mixed-effects models.
  *Methods in Ecology and Evolution* 4(2), 133–142.
  https://doi.org/10.1111/j.2041-210x.2012.00261.x — the source of the
  marginal and conditional R² the specification uses (section 5).
  **Not yet checked against the original**: confirm the details before
  submission.

## Not yet cited (spares, peer-reviewed)

- **Daganzo, C. F. (2009).** A headway-based approach to eliminate bus
  bunching: systematic analysis and comparisons. *Transportation Research
  Part B* 43(10), 913–921. https://doi.org/10.1016/j.trb.2009.04.002 —
  practical amounts of schedule slack cannot stop localized disruptions
  spreading system-wide *(abstract)*. A mechanism, if the discussion
  needs one.
- **El-Geneidy, A. M., Horning, J. and Krizek, K. J. (2011).** Analyzing
  transit service reliability using detailed data from automatic
  vehicular locator systems. *Journal of Advanced Transportation* 45(1),
  66–79. https://doi.org/10.1002/atr.134 — not yet read.

---

## User insights (primary research in section 2)

Five short semi-structured interviews: two transit planning and
operations staff, three regular bus riders. No names or personal details
recorded. The notes themselves are not kept here (see the Ethics
section).

- Planners: route-level statistics show *that* a route underperforms,
  not *where* the problem begins. They want stop, segment and route
  levels, and recurring problem areas rather than one-off incidents.
- Riders: notice a delay only when the bus reaches their stop. Named
  missed transfers and late arrivals as the costs, and routinely build
  in spare time.
- Design changes that came from them: stop-level signed deviation by
  sequence position as the outcome, and the route map coloured by mean
  absolute deviation.
- Limit: five non-random participants. They shaped the design and are
  not evidence in their own right.

---

## Open items

- [ ] Chen et al. (2009): confirm the direction of the distance effect
  in the full text (ScienceDirect, via the library). Until then the
  paper cites the correlation only (abstract re-checked 23 Nov).
- [ ] Nakagawa and Schielzeth (2013): check the citation against the
  original.
- [ ] Strathman & Hopper, Wessel et al.: read beyond the abstract before
  the paper.
- [ ] Citation style: section 2 gives each source both as author–date and
  as a footnote. Pick one. (The paper draft uses author–date only, with
  the proposal's reference list format.)
