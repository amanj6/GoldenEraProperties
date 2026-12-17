# Next round: open items after the first UI draft (14 Dec 2026)

Collected after the UI pass (commit 82a5008), before Yash's first look. Add his feedback under
"From Yash" and decide what to do with each item together. Nothing here has been started.

## From Yash

* (to fill in after the demo)

## Known UI issues

* **Phone messages cover a field briefly.** The pop-up confirmations ("Property details copied in", with
  Undo) sit near the bottom of the phone screen for a few seconds and can cover the field below.
* **Two different counts.** The step rail counts terms that still need something ("15 to add"); the
  Additional terms summary counts individual details. They can look inconsistent.
* **"Who pays" buttons and the keyboard.** Each choice is reached with Tab, not the arrow keys as in
  standard radio buttons. It works, but it isn't the usual pattern.
* **Saved company as owner.** Picking a saved company as the owner, with "lessor same as owner", leaves
  "The lessor is" set to "An individual" until it's changed by hand (existing behaviour).
* **Row lists on the phone.** The inventory and keys column headings are hidden on the phone, so a
  filled box loses its visible label (the screen-reader label is still there).
* **Starting-set cards on the phone** are tall; three of them take a full screen.

## Renewing uploaded contracts (added 17 Dec 2026)

* **Scans and photos:** patches can show on photos (a faint paper-colour box is visible on the
  synthetic test scan), the redrawn value is Helvetica, not the original font, and Tesseract can miss
  values. Measured on the Mac only: about 10 s to read a 4-page synthetic scan at upload, 12–17 s to
  renew it. Not measured on the Dell.
* **Black-ink signatures** on scanned pages other than the tenancy form are not removed automatically
  (they look like printed text); "Blank an area" handles them.
* **Amounts in words** are not found or changed.
* **Wording questions for Yash** (not legal advice, nothing changed): clause 8's "3 months notary
  notice" (Dubai Law 33/2008 art. 25 is generally read as requiring 12 months' notarised notice for
  eviction at the end of a term); the Nakheel, Empower, Lootah Gas, DEWA, Etisalat and du references
  in the fixed wording; clause 18 has no start date now that clause 19 is removed.

## Not yet tested

* A real iPhone (Safari, camera, HEIC photos, the on-screen keyboard over fields, drawing boxes with a
  finger on the renewal review).
* Real paper contracts and real phone photos, for renewal.
* The real Dell (Windows, its speed and memory, PaddleOCR there).
* Use by someone other than the developer: Yash's first-draft demo is the first.

## OCR follow-up (needs a go-ahead)

* Ejari certificate: read the property-details grid (headings above values), the single-word labels
  "Annual" and "Security", the tenant's Emirates ID, and choose between "Annual" and "Actual Annual
  Amount" for the rent, without making existing detection worse.
