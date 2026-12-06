# Run sheet: the guided diagnose demo (Twilio, TW-4101)

Spec `docs/superpowers/specs/2026-10-18-guided-diagnose-demo-design.md` §1 and GD-26, GD-27. Workspace
**Alfred** on production (Cloud Run, `asia-south1`). Alfred's cast is fixed (`seed_alfee`, #173): **Tushar**
(Admin) posts; **Jesh** (the CSM, Twilio's owner) acts; **Priya Nair** (Engineering) is Twilio's engineer;
Faiz (Sales) and Mei (Analytics) are not in this demo.

## 1. Before the day

1. **Deployed:** backend D1 (#170), D2 (#171), the fixed cast (#173) and D4 (#172), and frontend D1 (#192)
   and D3 (#193). Check the running revision includes them (Cloud Run console).
2. **Alfred is seeded on the fixed cast** (`seed_alfee` has run since #173): Tushar and Jesh can sign in,
   Jesh owns Twilio and Priya is its engineer.
3. **Jesh's Gmail is connected** (Settings, Mailbox) with two-way Gmail on for Alfred. The demo's reply is
   really sent from it.
4. **Slack:** an Alfred channel is synced and mapped to Twilio (Settings, Integrations, Slack); Tushar
   and Jesh are in it. Jesh has linked his own Slack, so the summary posts as him (else it posts as the
   bot).
5. **Jira:** the Jira connection is connected and agents may act. With a default project (KAN) the step
   asks "Create a KAN issue and assign it to Priya Nair?"; with none, it first asks "Which Jira project
   should this ticket go in?". If no Jira user has Priya's email (priya@alfee.io), the issue is made
   unassigned with the note "Priya has no account in Jira, so the issue is unassigned."
6. **An address you control** for the champion (the reply really goes there). Not `.example`, `.test`,
   `.invalid` or `twilio.com`: the seed refuses those.

## 2. Seed the demo data

The jobs run `sh -c`, so an override passes **one** string to `--args`; split arguments silently do
nothing. Dry run first (prints counts, writes nothing), then apply:

```bash
gcloud run jobs execute revenact-nightly --region asia-south1 --wait \
  --args="python manage.py seed_demo_twilio --diagnose --contact-email you@yours.com"

gcloud run jobs execute revenact-nightly --region asia-south1 --wait \
  --args="python manage.py seed_demo_twilio --diagnose --contact-email you@yours.com --apply"
```

The apply ends with one line on stdout and stderr: `seed_demo_twilio: applied on Alfred (org N), Twilio
(customer N): 6 open TW tickets, owner jesh@tryalfred.onworkspace.com`. It fails (non-zero) when Jesh or Priya
is missing, Jesh has no connected Gmail, the address is refused, or the result is not as expected.

It writes (idempotent: run it again any time):

- Jesh owns Twilio (always, the fixed cast). Priya Nair is Twilio's Engineering owner.
- Tickets: **TW-4101 "EU verification texts arriving late"** (critical, 2 days), TW-4099 and TW-4103
  (related), TW-4090 (unrelated), and the guided agent demo's TW-4096 and TW-4088. No links (no real issues).
- An earlier Slack thread, "EU delivery delays", filed on Twilio (9 days ago).
- Dana Smith's email "EU verification texts are still late", 2 days old, in **Jesh's** mailbox, from your
  address, with no reply.
- As before: the call 6 days ago, health falling 7.8 to 6.1, the champion's older reply.

## 3. The demo

1. **Tushar**, in the mapped channel, posts exactly:
   "@Jesh Twilio is unhappy with us. Their EU verification texts are arriving 40+ seconds late and sign-ups
   are timing out (TW-4101). Can you please diagnose? It's urgent."
2. Within about a minute **Jesh** gets a to-do from Tushar and a high-priority item, both titled
   **"Twilio: EU verification texts arriving late (TW-4101)"** (bell: "Priority: ...").
3. Jesh opens it (phone width works). The agent asks **"Should I diagnose?"** with "Twilio's health dropped
   from 7.8 to 6.1." under it.
4. **Yes.** "Alfred is working..." for a few seconds (three model calls: search, diagnosis, plan). Then
   the summary, **Findings**, **Related Jira issues** (TW-4101 first, "Named in the message"),
   **Related conversations**, **Related emails** (Dana's, "No reply yet") and **What I found** (a Jira issue
   is needed; Priya Nair handles Engineering for Twilio; Dana Smith's email from 2 days ago has no reply
   yet; the health line).
5. The plan, one question at a time (the planner writes it from the data; expect):
   - **"Create a KAN issue and assign it to Priya Nair?"**: the card shows the summary, project and
     assignee; **Change** picks someone else. Yes: "Created KAN-n, assigned to Priya Nair."
   - **"Reply to Dana Smith's email from 2 days ago?"**: the email card, editable with **Edit**; "Goes as
     a new email with the original quoted." Yes: sent from Jesh's Gmail to your address.
   - **"Tell Tushar in Slack what's done?"**: the summary with the Jira key and link as chips. Yes: posted
     in Tushar's thread.
6. **Done**: everything is in History and on Twilio's timeline.

## 4. If something is off

| What you see | Why, and what to do |
|---|---|
| No to-do for Jesh after a minute | The tag check runs on the per-minute tick: the channel must be synced and mapped, Tushar and Jesh members. Check the message reached Alfred (Work, Tushar's Slack). |
| The title has no "(TW-4101)" | Jesh can't read TW-4101, or the seed didn't run: rerun the seed (dry run shows counts). |
| The question reads "Twilio's health dropped ... Should I diagnose?" | The message didn't name the ticket or ask to diagnose: post it exactly as above. |
| No steps after the diagnosis | The planner didn't answer (logs: `diagnose plan ... no plan`). The diagnosis stands; run the demo again with a new message. |
| No reply step | Jesh's Gmail isn't connected or can't send, or the email isn't in his mailbox: reconnect, rerun the seed. |
| No Slack step | The message's Slack connection isn't usable for agents (Settings, Integrations, Slack). |

**Running it again:** reseed (idempotent), then post a **new** message; reject or finish the earlier item
first. One Jira issue is made per Slack message, and each reply is really sent.
