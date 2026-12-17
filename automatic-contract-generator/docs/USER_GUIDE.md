# Using the tenancy contract generator

This is the everyday guide. For setup and hosting, see the [README](../README.md).

## First time

1. Open the app's address on the laptop or the iPhone. The first visit asks you to create the account.
   Any password is accepted, short or long. Let Safari save it in your Keychain so Face ID or Touch ID
   fills it in.
2. Right after, the app shows your **recovery code** (like `ABCD-EFGH-JKLM-NPQR`). Write it down or
   keep it in Notes. It is shown only once, and it is how you get back in if you forget the password.
3. Optionally, in **Settings**, turn on **two-step sign-in** and scan the QR code with an authenticator
   app. Each device stays signed in for 180 days.
4. Optionally, in Settings, choose the default contract date (today, or blank) and how page 3's
   "Additional Terms" box is used (a pointer to the addendum, or left blank).
5. Add your own details under **People** (yourself as owner/lessor, or your company) and your units
   under **Properties**. The app starts empty on purpose.

On the iPhone, use Safari's **Share → Add to Home Screen** to open it like an app.

## Making a contract

The start page offers **Start a new contract**, **Continue a draft**
and **Renew a contract** (copies a created contract and opens it at Dates & rent).

A new contract opens at **Documents (optional)**: take a photo, choose files, or **Skip, I'll type it
in**. Then come People, Property, Dates & rent, Additional terms and Review & create. **＋ Add document**
at the top adds a document from any step, so typed values and values from documents sit in the same
draft. Each step ends with **Save and continue**:

* It moves on only once the server has saved your changes. The top of the page says **✓ All changes
  saved** only then.
* If saving fails (no connection, server down), your changes stay on screen, the reason is shown, and
  **Retry** saves them. Nothing is ever replaced by an older copy.
* Changes from the other device appear within about 30 seconds, or as soon as you return to the
  window. If both devices changed the *same* value, the app shows both versions and you choose.

### Documents (OCR)

* Pick the **document type** and, for Emirates IDs, passports / foreign ID cards and trade licences,
  **whose** document it is (owner, lessor or tenant). Values only ever go to that person.
* **Passport or ID card (other country)** works for any nationality. The name and number are read from
  the machine-readable lines (the rows with `<<<`), whose check digits catch misread characters. Using
  the number also sets the ID document to "Passport or ID from another country" with the country.
* **Reading language:** **English**, or **Arabic and English** for bilingual documents. Arabic text that is
  found is shown under "Arabic text found (for reference)", exactly as read. It isn't translated, and it's
  never put into a field, because the contract prints English only. Names are suggested only from the
  English on the document.
* On the iPhone, **Take photo** opens the camera. Lay the document flat, in good light, filling the frame.
* **Photos open in the photo editor:**
  * the suggested edges are shown with four corners you can drag;
  * **Turn** and **Tilt** straighten it;
  * **Gentle enhancement** is **off unless you tick it**. It evens out uneven light without turning faint
    marks black, but in testing it sometimes made reading worse, so try it only on a badly lit photo;
  * **Original / Enhanced** compares the two when enhancement is on.
  Then press **Use this**, or **Use original** if the straightened view looks worse. **Retake** and **Choose
  another file** are there too.
* **Read again:** after reading, you can read the same document again with the original photo, after
  adjusting it, or in the other language. The new results replace the old suggestions for that document.
  The photo is kept on the server only until you press **Done with this document**, and for at most 30
  minutes.
* iPhone photos in HEIC format are converted to JPEG by Safari. If a browser can't convert one, the
  message explains how to save it as JPEG.
* Each value found appears as a **suggestion** that says where it was found (for example "in the Tenant
  name box of the tenancy form"), how it was read (digital text, or a photo with OCR) and the exact
  text it came from. Check it, correct it if needed, then **Use this**. "Check carefully" means the
  match or the reading was uncertain.
* The current Dubai tenancy form is read box by box, so printed labels are never mistaken for values
  and empty boxes stay empty. Older layouts and other documents are read by their labels.
* If a suggestion disagrees with a value you already have, the app shows both and changes nothing until
  you choose.
* Files are deleted from the server once you're done with them; photos waiting to be read again are
  deleted after 30 minutes. Only the values you accept are kept.
* **Settings → Advanced → Reading engine** picks Tesseract or PaddleOCR when both are installed. Most
  people never need to change it.

### ID document: Emirates ID, or a passport / ID from another country

For the lessor and tenant, choose **Emirates ID**, or **Passport or ID from another country** (then pick
Passport or National ID card and type the issuing country). The form's ID box then prints, for example,
"Passport N1234567 (India)". Saved people remember which kind of ID they have.

### Saved people and properties

On the People or Property step, pick a saved entry from the list and press **Use**. If it would replace values you already typed, the
app lists them first, and you can **Undo** straight after. The contract keeps its own copy, so later edits
to a saved profile don't change contracts already made. **Save as person** / **Save as property** does the reverse.

### Dates & rent

* After a start date, the app suggests an end date one year less a day (01/02/2027 → 31/01/2028).
  It is filled in only if you press it.
* Rent, contract value and deposit are separate amounts. **Use the annual rent** only copies the
  figure when you press it.
* **Split an amount into cheques** (under the payment schedule) makes editable rows that add up
  exactly; any odd fils go on the first cheque. If you change the rows, the total and the difference
  from the contract value are shown. The schedule is printed only if you tick it.

### Additional terms

1. **Starting set:** Furnished apartment, Unfurnished apartment, My standard (once saved) or an empty
   addendum. The one matching the property is highlighted. **Change** lets you switch later; answers
   you already typed are kept.
2. **Details for this deal:** yes/no questions (early-leaving penalty, renewal charge, maintenance
   threshold), who pays each utility, what the tenant pays for when leaving, the inventory with
   condition, keys and access devices, and any other agreed conditions. A blank used by several
   clauses is asked once.
3. **Clauses in this contract** lists what is included and, separately, what is not. **Remove**
   shows an **Undo**. **Save as my standard** keeps the selection, order, wording and who-pays choices,
   never amounts, dates or names.
4. **Advanced** has the full wording, reordering, your own clauses and saved wording. **Compare with
   original sample** shows the wording from your earlier contracts next to the plain-English version.

The live preview (beside the form on the laptop, below it on the phone) shows the addendum as it will
read, with missing blanks in red. The plain-English wording is a drafting aid: it has not been legally
reviewed and may not have exactly the same legal effect. Have your standard set checked once by a
Dubai lawyer. Clauses about money or penalties carry a ⚖ mark.

## Review & create

1. The review shows the whole contract once: people, property, dates, rent and payment, the full
   addendum text, inventory items with their condition, the page-3 lines, and where each value from
   a document came from.
2. Anything missing, too long for its line, or where documents disagree is listed at the top with a
   **Fix** button that takes you to that box. Disagreements must be resolved (pick a value or dismiss
   the suggestion) before creating the contract.
3. Tick **I've checked everything above** and press **Confirm and create contract**, once.
4. If you change anything afterwards, the review lists just those changes (before → after) and asks
   you to confirm once more. Unchanged items are not asked again, and old downloads are withdrawn.
5. **Download** offers (all built from the same confirmed version, which is stamped in each file):
   * **Print PDF:** the official form with your values, plus the addendum pages.
   * **Editable PDF:** the same, with fillable boxes (including blank ones) for last-minute changes.
   * **Word addendum:** the addendum as an editable .docx.
   * **Print**, and **Share** (iPhone share sheet: Mail, WhatsApp, Files and so on).
   Changes made inside a downloaded file are **not** copied back into the app.
6. If something is still missing you can download an **incomplete draft**. Every page is marked
   "INCOMPLETE DRAFT – NOT FOR SIGNING". Don't give those out for signature.

If a value is too long for its line on the form, the app tells you which one and roughly how much to
shorten it. It never squashes or cuts text.

## Renewing an old contract (uploaded)

**Renew a contract → Upload an old contract** takes a PDF, or photos of each page in order (up to 12
pages and 25 MB). The upload is kept exactly as it is. The renewal is a **copy** of it with new dates
and amounts: wording, clause order and layout are not rebuilt.

1. **New dates and amounts.** Each row shows what was read from the old contract ("Was: …, page 1")
   and a New box. Dates are suggested (start = day after the old end, end = one year later less a day);
   amounts start as last year's. The admin charge is never filled in for you. If an old value wasn't
   found, type it and the app searches for it. Values read from a scan or photo say "read from a scan:
   check it" and can be corrected.
2. **Review.** The pages shown are drawn from the exact file you download.
   * **What changed:** each value, old → new, and the pages where it was changed. A value is changed
     on its own only when it sits in the tenancy form's own box, or next to its own wording (for
     example "Security Deposit"). The same number anywhere else is listed under **Needs your
     decision**, unticked, and stays as it is unless you tick it.
   * **Couldn't change / not found** says why. Use **Point to a value** and drag a box around the old
     value on the page, or change it by hand on the printed copy.
   * **Signatures removed:** signature pictures, stamps and signature dates in the signature areas.
     Logos only partly inside an area are kept and listed. **Blank an area** removes anything else
     (drag a box); **Restore** puts it back.
   * Press **Apply and remake the copy** after ticking, pointing or blanking.
3. Tick **I've looked at every page**, then **Create renewal**. Download, Print and Share use that
   exact file. Any later change needs the confirmation again.

**Scans and photos** are harder. Values are read with OCR, covered with the paper colour and redrawn
in a plain font, and the page becomes a picture with no hidden text. The patch and font can show,
especially on phone photos with shadows or creases, and OCR can miss or misread a value: look at every
changed value on the page, use **Point to a value** for missed ones, and **Blank an area** for black-ink
signatures outside the tenancy form. If a page is too poor, upload a clearer scan; the app never
rebuilds the contract from the standard form on its own.

Amounts written in words ("Eighty five thousand") are not searched for. Check them yourself.

## Good to know

* Signatures, dates of signing and stamps are left blank for wet ink.
* The app doesn't register anything with Ejari. Register the signed contract through the usual channels.
* Arabic can't be typed into the fields. Enter names in English as they appear on the document.
* **Renew** a contract to copy it: the copy needs its own confirmation before it can be created.
* **Settings → Download backup** saves everything to one file. Keep it private: it contains ID numbers.
* Forgot your password? On the sign-in page press **Forgot password?**, then enter your email, the
  recovery code and a new password. You are signed straight in and shown a new recovery code (each code
  works once), so save the new one in place of the old.
* Lost the recovery code? While signed in, **Settings → Recovery code → Make a new recovery code**. If
  you've lost both the password and the code, use **Reset by email** (if email is set up), or ask
  whoever runs the server (README section 8).
