# Demo script

Start with a clean walkthrough stage. This reset is destructive to seeded demo state; run it only on the demo stage:

```sh
CONFIRM=RESET make walkthrough-reset
```

Run scenarios from the repository root. `make scenario` changes demo stage state and requires AWS credentials. In the steps below, “phone” means the clearly labelled **Simulated phone** UI.

## 1. Report: Deepak pin and Hindi voice note

**Setup:** `CONFIRM=RESET make walkthrough-reset`, then `NOREPORT=1 make scenario NAME=s2`. This puts Priya, Aman, Neha and Kabir on duty near Patna Junction and sends nothing, so the report on camera is the only one. (Plain `make scenario NAME=s2` also sends a scripted Deepak report; use it only when no voice note is being recorded.)

**Taps:** Open the Simulated phones view. On Deepak's phone, send a location pin near Patna Junction first, then upload the recorded Hindi voice note.

**Expected screen:** A new report/case appears in the dashboard queue with location and voice attachment. The triage indicator reads `AI: stub` while deterministic triage is active.

**Fallback:** If microphone permission or live transcription is unavailable, upload a prepared synthetic voice note; show the received report and explain that the live audio path uses Amazon Transcribe.

## 2. Triage on dashboard

**Setup:** Continue from shot 1; open Operations and select the case.

**Taps:** Select the new queue item and open its detail panel.

**Expected screen:** Case status, urgency, report summary, and offers are visible. `AI: stub` should remain visible for stubbed triage.

**Fallback:** Reload the Operations view or select the case from the open queue if the live update has not arrived.

## 3. Race: Priya web view and Aman simulator

**Setup:** `make scenario NAME=s2`.

**Taps:** Open Priya's volunteer web view and Aman's simulated phone offer. Tap **Accept** on both at nearly the same time.

**Expected screen:** One volunteer is assigned; the other sees the offer unavailable or a lost-race result. The dashboard case detail identifies the winning claim.

**Fallback:** If timing misses, reset and rerun S2, then repeat the two taps. Do not use a different case for the race shot.

## 4. Reached, outcome, and spoken reply

**Setup:** Continue from the winning S2 assignment.

**Taps:** The winning volunteer taps **Reached**, then picks the outcome (for example "Items given"). No coordinator step: the reporter's phone receives the closing text and a spoken Hindi voice note (Amazon Polly) automatically, and the volunteer gets a thank-you.

**Expected screen:** The case timeline shows reached/outcome state. The simulated reporter thread shows the reply; an available spoken response is rendered as an audio message generated through Polly.

**Fallback:** If outbound WhatsApp is blocked, show the response in the simulated phone thread and identify it as simulated delivery. If audio playback fails, show the audio bubble and state that Polly produced it.

## 5. Medical urgency

**Setup:** `make scenario NAME=s7`.

**Taps:** On Meera's simulated phone, send a pin near Kankarbagh and the Hindi message `woh hil nahi rahe, saans dheemi hai`.

**Expected screen:** The report appears with medical urgency/priority and a case is opened for coordinator attention.

**Fallback:** If Meera's phone is not visible, reset and rerun S7; use the report form with the same seeded scenario content.

## 6. Caretaker bed update

**Setup:** `make scenario NAME=s5`.

**Taps:** Dashboard: Shelters → Danapur Women Night Shelter → **Ask for beds**. On the Shelter caretaker simulated phone, record or upload `aaj saat bed khaali hain`.

**Expected screen:** Free beds update from 2 to 7, with the caretaker response reflected in the shelter view, usually within about 30 seconds.

**Fallback:** If voice recognition is unavailable, send the same phrase as text from the caretaker phone and explain that this fallback isolates the bed parser from the Transcribe service.

## 8. Escalation and manual assignment

**Setup:** `make scenario NAME=s3` (the scenario uses a shortened timer scale by default).

**Taps:** Leave Kabir's offers unanswered until the case shows Escalated. In Operations, open the case, and in **Assign manually** pick Kabir, type a short reason and press **Assign**. Kabir's simulated phone receives the assignment with Reached / Can't find buttons.

**Expected screen:** The case shows escalation after unanswered offers, then the assigned volunteer after the coordinator action.

**Fallback:** s3 runs timers at 0.1× by default, so escalation arrives about 60–75 s after the first offer; cut the wait in the edit. If the take goes wrong, run `CONFIRM=RESET make walkthrough-reset` and `make scenario NAME=s3` again. A second Assign on the same case is refused with "Case already assigned".
