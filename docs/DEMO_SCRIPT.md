# Demo script

Start with a clean walkthrough stage. This reset is destructive to seeded demo state; run it only on the demo stage:

```sh
CONFIRM=RESET make walkthrough-reset
```

Run scenarios from the repository root. `make scenario` changes demo stage state and requires AWS credentials. In the steps below, “phone” means the clearly labelled **Simulated phone** UI.

## 1. Report: Riya pin and Hindi voice note

**Setup:** `make scenario NAME=s2` (seeds nearby volunteers and sends its scripted report; for the shot, use the Riya simulated phone to create the map-pin plus Hindi voice-note report).

**Taps:** Open the Simulated phones view. On Riya's phone, set a pin in Patna, record or upload a short Hindi voice note, and send.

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

**Taps:** The assigned volunteer marks the person reached, records an outcome, and the coordinator sends the reply to the reporter.

**Expected screen:** The case timeline shows reached/outcome state. The simulated reporter thread shows the reply; an available spoken response is rendered as an audio message generated through Polly.

**Fallback:** If outbound WhatsApp is blocked, show the response in the simulated phone thread and identify it as simulated delivery. If audio playback fails, show the audio bubble and state that Polly produced it.

## 5. Medical urgency

**Setup:** `make scenario NAME=s7`.

**Taps:** On Meera's simulated phone, send a pin near Kankarbagh and the Hindi message `woh hil nahi rahe, saans dheemi hai`.

**Expected screen:** The report appears with medical urgency/priority and a case is opened for coordinator attention.

**Fallback:** If Meera's phone is not visible, reset and rerun S7; use the report form with the same seeded scenario content.

## 6. Caretaker bed update

**Setup:** `make scenario NAME=s5`.

**Taps:** Dashboard: Shelters → Danapur Women Night Shelter → **Request bed count**. On the Shelter caretaker simulated phone, record or upload `aaj saat bed khaali hain`.

**Expected screen:** Free beds update from 2 to 7, with the caretaker response reflected in the shelter view, usually within about 30 seconds.

**Fallback:** If voice recognition is unavailable, send the same phrase as text from the caretaker phone and explain that this fallback isolates the bed parser from the Transcribe service.

## 8. Escalation and manual assignment

**Setup:** `make scenario NAME=s3` (the scenario uses a shortened timer scale by default).

**Taps:** Leave Kabir's offer unanswered until the escalation timer advances. In Operations, select the escalated case and use the coordinator's manual assignment action to assign an available volunteer.

**Expected screen:** The case shows escalation after unanswered offers, then the assigned volunteer after the coordinator action.

**Fallback:** For a slow timer, rerun `make scenario NAME=s3 SCALE=0.01`. If no volunteer can be assigned, restore the roster with `CONFIRM=RESET make walkthrough-reset`, rerun S3, and verify the escalation state in the case detail.
