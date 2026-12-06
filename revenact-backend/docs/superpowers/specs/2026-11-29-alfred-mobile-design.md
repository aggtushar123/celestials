# Alfred on the phone and the wrist (2026-11-29)

Owner request (2026-11-29): an iPhone app and an Apple Watch app. The To-Do list comes to you: an
item pops up, you tap or say Yes or No, and Alfred does the rest. Anything asked in the web chat can
be asked from the phone. Android (Play Store) follows; there is no Apple Developer account yet, so
the first builds are tested in the simulators.

Builds on Work's feed (`services/work/feed.py`), Recommended work (`services/work/deciding.py`),
agent bundles (`services/agents/bundle_run.py`), notifications (`services/notifications`), Ask
Alfred (`services/copilot`) and the live health drop alerts (`services/work/drop_alerts.py`).

## 1. Where we are today

| Piece | Today | For mobile |
|---|---|---|
| To-Do | `GET /work/feed/`: ten kinds in eight groups, built for a wide page | too much for a wrist; a decision needs a form (assignee, date, reason) |
| Deciding a suggestion | `POST /work/recommendations/<id>/assign/` and `/dismiss/` | each needs fields a tap cannot give |
| Deciding an agent's bundle | `POST /agents/bundles/<id>/run/` and `/reject/` | fine, but nothing says whether running it reaches a customer |
| Telling people | in-app notification over a WebSocket; Slack DM for a health drop | nothing reaches a phone that is not on the page |
| Chat | `POST /copilot/messages/` | usable as it is |
| Sign-in | email, password, optional MFA; Google and Microsoft through the browser | tokens work as they are; the browser flows need a mobile redirect |
| Voice | none | none needed server-side: the device dictates, the text goes to chat |

## 2. What the person sees

A critical ticket lands on Acme. Within two minutes Priya's watch taps her wrist:

> **Alfred** Acme Corp needs attention. *Yes · No*

**Yes** makes the task Alfred suggested, for the person it suggested, with its default date. **No**
dismisses it as not relevant. On the phone the same item opens with its reasons. Asked "what
happened with Acme?" by voice, Alfred answers from the same chat as the web.

An agent's proposal that would email a customer, post in Slack or write to Jira is never run by one
tap or one word: the phone says what will leave and asks again.

## 3. Decisions (AM-n)

### Clients

- **AM-1, the phone app is React Native with Expo; the watch app is native Swift.** One phone
  codebase gives iPhone now and Android later, in the language the web frontend is already written
  in. A watchOS app cannot be React Native; it is small (one item, Yes and No, a short question)
  and is written in SwiftUI. Wear OS is not in scope.
- **AM-2, the watch stays small.** Yes and No on the item in front of you, a count of what waits, a
  short spoken question and a short answer. Long answers, drafting and anything with a form stay on
  the phone.
- **AM-3, the apps hold no business rules.** What an item is, what Yes does to it and whether it
  needs a second confirmation are all the server's answers (AM-6, AM-7). A new kind of item reaches
  the apps without a release.

### Backend (`services/mobile`)

- **AM-4, a device registers its push token.** `Device`: the member, the platform (`ios`,
  `watchos`, `android`), the token, the environment (`sandbox`, `production`). A token belongs to
  one member at a time: registering it again moves it. Signing out unregisters it. A token the push
  service says is gone is disabled, not retried.
- **AM-5, a push is a notification the member already gets.** Nothing new decides who is told what:
  when a `Notification` of a work kind is created, the same sentence is pushed to that member's
  devices. No Apple key configured means no push and no error. **The lock screen says nothing
  about a customer by default**: the push reads "Something needs your decision" unless the member
  turns lock-screen detail on, in which case it carries the notification's own sentence. A push
  about one decidable item carries its reference, so Yes and No on the notification work without
  opening the app.
- **AM-6, one compact feed of what can be answered Yes or No.** `GET /mobile/feed/`: Alfred's
  suggestions and agents' waiting bundles the member may decide, newest first, each with a title,
  up to two reasons, its record, the labels for Yes and No, and `confirm` (AM-7). Tasks, questions
  and drafts stay in the full feed, which the phone reads as the web does.
- **AM-7, one decide endpoint, and a guard on what leaves the company.**
  `POST /mobile/decide/ {ref, answer}`. For a suggestion, Yes assigns it to the suggested person
  (the member, when nobody is suggested) with the default title, date and priority; No dismisses it
  as not relevant. For a bundle, Yes runs it and No rejects it as not relevant. **A bundle with a
  step that reaches outside Alfred** (an email to a customer, a Slack reply, a Jira issue or
  comment, a survey or campaign send) answers `409 needs_confirmation` with what will leave, and
  runs only when the request repeats with `confirmed: true`. A misheard "yes" therefore cannot send
  anything. Every decision goes through the same functions, rights checks and audit events as the
  web's.

### Sign-in, voice, chat

- **AM-8, sign-in is the existing one.** Email, password and MFA return the same tokens. Google and
  Microsoft sign-in get a mobile redirect in M2, when there is an app to redirect to.
- **AM-9, voice is the device's.** Dictation happens on the phone or watch; text goes to the
  existing chat and to `decide`. No audio is sent to or stored by Alfred.
- **AM-10, "Yes" and "No" by voice act on the item on screen only**, and are subject to AM-7 like a
  tap.

### The watch (added with delivery 3)

- **AM-11, the watch signs in with a code from the phone.** Nobody types an email, a password and a
  two-factor code on a wrist, and passing the phone's tokens to the watch would need native code in
  an Expo app. Instead the phone, already signed in, asks for a pairing code
  (`POST /mobile/pairing/`); the watch sends it (`POST /mobile/pairing/claim/`) and gets tokens of
  its own. Eight digits, five minutes, one use, one live code per member, only a keyed hash stored,
  guessing throttled as sign-in is. The watch's tokens carry the two-factor claim only if the
  phone's session had it. So the watch works with the phone out of reach.
- **AM-12, a notification on the wrist is the phone's.** iOS mirrors the phone's notification, with
  its Yes and No, to a paired watch; the phone app answers. The watch app adds the list on demand,
  not a second push.

## 4. Out of scope

- Wear OS; iPad and tablet layouts.
- Offline decisions (a decision needs the server).
- Editing a suggestion's assignee or date from the watch (the phone opens the full form).

## 5. Open questions for the owner

1. The Apple Developer account ($99 a year): needed for real push notifications, TestFlight and the
   App Store. Until then everything is tested in the simulators.
2. The app's name and bundle identifier in the stores.

## 6. Deliveries

- **M1, backend for mobile.** `services/mobile`: devices, lock-screen setting, the push sender
  (Apple; a no-op until a key is configured), the compact feed and `decide` with the confirmation
  guard.
- **M2, phone app: To-Do.** Expo app: sign in (with the mobile redirect for Google and Microsoft),
  the feed, an item, Yes and No, notifications with Yes and No on them.
- **M3, watch app.** SwiftUI: pairing (AM-11), the list on the wrist, Yes and No with the
  confirmation step. The complication with the count waits for a machine with Xcode: a widget
  extension cannot be built or checked without it.
- **M4, voice and chat.** "Yes" and "No" by voice; Ask Alfred by voice or text on phone and watch.
- **M5, the rest of chat on the phone.** Drafting and approving replies, creating tasks, looking up
  a record.

Each backend delivery ships with unit, integration and end-to-end tests, `docs/API_CONTRACTS.md` and
`docs/data-classification.md` updates, and audit events with ids and counts only.
