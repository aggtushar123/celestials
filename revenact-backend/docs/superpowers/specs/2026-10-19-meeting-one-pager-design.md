# Meeting preps for a named guest, and the customer one pager (2026-10-19)

Owner request (2026-10-19): Jesh makes a calendar event whose description says "Faiz, can you make a one
pager?", with Faiz as a guest. The prep should go to Faiz, who prepares the one pager with the usual
review-and-run. When nobody is asked (Tushar organises a talk with his manager about last month's sales
review and presents it himself), the organiser prepares, as today.

## Decisions (OP-n)

- **OP-1, the description names the prep too.** A meeting's title, else its description, names its prep:
  "sales review", "portfolio review", or "one pager" ("one-pager", "onepager", "1 pager", "1-pager").
  Owner: any prep can be triggered from the description.
- **OP-2, who prepares.** The first guest the description names (full name, first name, @name or email,
  matched as a whole word) who is an active member of the meeting's workspace, other than the organiser.
  Nobody named: the organiser. A name that is not a guest is never asked.
- **OP-3, theirs alone.** The bundle is the preparer's alone (`routed_user`), as a meeting bundle always
  was; the organiser who asked does not see it. Its payload carries `asked_by` (the organiser's name) and
  the question opens "<organiser> asked you to prepare for <meeting> <day> at <time>." instead of "You
  have <meeting> ...".
- **OP-4, the one pager** (`report.onepager`, "Prepare the one pager"; CS and Sales, under the
  preparer's own agent; Ask; made only by the meeting check) is about the meeting's customer (else its
  account), on that record. No bundle when the meeting has none, or the preparer may not open it. The
  step may be run only while they still may.
- **OP-5, what it reads**, as the preparer, with no model call: health now and 30 days ago, ARR (in the
  workspace currency), renewal, seat use, last contact; open High or Critical tickets and open deals they
  may see, deals won or lost in 30 days; risks (the portfolio brief's reasons); up to five talking points
  written from those figures (renewal within 90 days, the health fall, tickets, the biggest open deal,
  a quiet relationship), and a three-sentence summary.
- **OP-6, the file.** One 16:9 slide (.pptx), in the portfolio deck's look: title, meeting line, summary,
  four tiles (health, ARR, renewal, seats), then tickets and deals, risks, talking points.
  `GET /agents/bundles/<id>/steps/<step id>/one-pager/`, the preparer alone, else 404; `no-store`.
- **OP-7, audit.** `one_pager.prepared` (counts), `one_pager.downloaded`, `agent_bundle.made` gains
  `to_guest`.
