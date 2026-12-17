export type Kind = "text" | "date" | "money" | "eid" | "email" | "phone" | "area" | "usage" | "digits";

export interface FieldDef {
  key: string;
  label: string;
  section: "parties" | "property" | "terms";
  kind: Kind;
  role?: "owner" | "lessor" | "tenant";
  companyOnly?: boolean;
  hint?: string;
  placeholder?: string;
}

// Mirrors backend/app/domain.py FIELDS (the server re-validates everything).
export const FIELDS: FieldDef[] = [
  { key: "contract_date", label: "Date of contract", section: "terms", kind: "date", hint: "The date in the form's header. Not a signature date." },
  { key: "owner_name", label: "Owner's name", section: "parties", kind: "text", role: "owner" },
  { key: "lessor_name", label: "Lessor's name", section: "parties", kind: "text", role: "lessor" },
  { key: "lessor_eid", label: "Lessor's Emirates ID", section: "parties", kind: "eid", role: "lessor", placeholder: "784-YYYY-NNNNNNN-N" },
  { key: "lessor_licence_no", label: "Licence no.", section: "parties", kind: "text", role: "lessor", companyOnly: true },
  { key: "lessor_licensing_authority", label: "Licensing authority", section: "parties", kind: "text", role: "lessor", companyOnly: true },
  { key: "lessor_email", label: "Lessor's email", section: "parties", kind: "email", role: "lessor" },
  { key: "lessor_phone", label: "Lessor's phone", section: "parties", kind: "phone", role: "lessor" },
  { key: "tenant_name", label: "Tenant's name", section: "parties", kind: "text", role: "tenant" },
  { key: "tenant_eid", label: "Tenant's Emirates ID", section: "parties", kind: "eid", role: "tenant", placeholder: "784-YYYY-NNNNNNN-N" },
  { key: "tenant_licence_no", label: "Licence no.", section: "parties", kind: "text", role: "tenant", companyOnly: true },
  { key: "tenant_licensing_authority", label: "Licensing authority", section: "parties", kind: "text", role: "tenant", companyOnly: true },
  { key: "tenant_email", label: "Tenant's email", section: "parties", kind: "email", role: "tenant" },
  { key: "tenant_phone", label: "Tenant's phone", section: "parties", kind: "phone", role: "tenant" },
  { key: "property_usage", label: "Property usage", section: "property", kind: "usage" },
  { key: "plot_no", label: "Plot no.", section: "property", kind: "digits" },
  { key: "makani_no", label: "Makani no.", section: "property", kind: "digits" },
  { key: "building_name", label: "Building name", section: "property", kind: "text" },
  { key: "property_no", label: "Property no.", section: "property", kind: "text" },
  { key: "property_type", label: "Property type", section: "property", kind: "text", placeholder: "e.g. Apartment, Villa, Office" },
  { key: "area_sqm", label: "Property area (sq m)", section: "property", kind: "area", placeholder: "e.g. 85.47" },
  { key: "location", label: "Location", section: "property", kind: "text" },
  { key: "dewa_premises_no", label: "Premises no. (DEWA)", section: "property", kind: "digits" },
  { key: "start_date", label: "Contract start date", section: "terms", kind: "date" },
  { key: "end_date", label: "Contract end date", section: "terms", kind: "date" },
  { key: "contract_value", label: "Contract value", section: "terms", kind: "money" },
  { key: "annual_rent", label: "Annual rent", section: "terms", kind: "money" },
  { key: "security_deposit", label: "Security deposit amount", section: "terms", kind: "money" },
  { key: "payment_mode", label: "Mode of payment (as printed)", section: "terms", kind: "text" },
];
export const FIELD: Record<string, FieldDef> = Object.fromEntries(FIELDS.map((f) => [f.key, f]));

export interface FieldValue {
  v: any;
  src: null | { type: string; label?: string; page?: number; confidence?: number; method?: string; where?: string; read?: string; edited?: boolean };
}

export interface VarDef {
  kind: "text" | "money" | "date" | "choice" | "bound";
  label: string;
  hint?: string;
  source?: string;
  multiline?: boolean;
  options?: (string | { value: string; label: string; text: string })[];
}

export interface Clause {
  id: string;
  key: string;
  title: string;
  text: string;
  vars_def: Record<string, VarDef>;
  vars: Record<string, any>;
  included: boolean;
  sensitive: boolean;
  note: string;
}

export interface Suggestion {
  id: string;
  field: string;
  value: any;
  confidence: number;
  low_confidence: boolean;
  unreadable: boolean;
  page: number;
  source: string;
  method: string;
  /** How the value was matched, e.g. "Found in the Tenant name box of the tenancy form". */
  where?: string;
  /** How the text was read, in words: "digital text", "photo or scan" or "picture inside the PDF". */
  read?: string;
  match?: "box" | "label" | "pattern" | "mrz";
  snippet: string;
  note: string;
  status: "pending" | "accepted" | "rejected";
  upload_id?: string;
  /** ID-number suggestions: which kind of document it came from. */
  id_type?: "emirates_id" | "other";
  id_doc?: "passport" | "national_id";
  id_country?: string;
}

export interface DraftData {
  schema_version: number;
  doc_type: "tenancy";
  intake_mode: null | "manual" | "upload" | "both";
  fields: Record<string, FieldValue>;
  parties: {
    lessor_kind: "person" | "company";
    tenant_kind: "person" | "company";
    lessor_same_as_owner: boolean | null;
    lessor_id_type?: "emirates_id" | "other";
    lessor_id_doc?: "passport" | "national_id";
    lessor_id_country?: string;
    tenant_id_type?: "emirates_id" | "other";
    tenant_id_doc?: "passport" | "national_id";
    tenant_id_country?: string;
    applied: Record<string, { profile_id: string; name: string; applied_at: string }>;
  };
  property: {
    profile_id: string | null;
    profile_label: string | null;
    furnishing: "furnished" | "unfurnished" | "partly_furnished" | "unknown";
    utilities: { service: string; provider: string; responsible: string }[];
    keys: { item: string; qty: string }[];
    handover_notes: string;
  };
  inventory: { include: boolean; items: { id: string; item: string; qty: any; condition: string }[] };
  payment: {
    method: null | "cheques" | "bank_transfer" | "cash" | "custom";
    cheque_count: number | null;
    custom_text: string;
    schedule: { date: string; amount: number | null; note: string }[];
    schedule_in_addendum: boolean;
  };
  clauses: Clause[];
  page3: { mode: "note" | "lines" | "blank"; lines: string[] };
  suggestions: Suggestion[];
  uploads: any[];
  addendum?: { pack: string | null };
  /** "quick": the 3-step Quick contract. Absent: the flexible workflow. Set by the server only. */
  flow?: "quick";
  quick?: QuickData;
  /** Set by the server on a renewal: the original contract it was copied from. */
  renewal_of?: string;
  signoff?: { at?: string; file?: { name: string; sha256: string; size: number; revision: number } };
}

export interface QuickData {
  admin_charge: number | null;
  items: string[];
  custom_items: string[];
  items_from_profile: boolean;
  no_item_list: boolean;
  address_override: string;
  wording: { furnished: string[]; unfurnished: string[] };
  wording_hash: string;
}

export const QUICK_ITEMS = [
  "TV", "Gas cooker", "Refrigerator", "Washing machine", "Sofa cum bed", "Sofa", "Centre table",
  "Dining table and chairs", "Double bed", "Single bed", "Mattress", "Wardrobe", "Curtains", "Microwave",
  "Oven", "Dishwasher", "Water dispenser", "Air conditioners", "Bedside tables", "Dressing table", "TV unit",
  "Study desk and chair", "Iron and ironing board", "Vacuum cleaner", "Kitchen utensils", "Lights",
];

export const RENEW_STEPS = [
  { key: "renewal", label: "New dates and amounts" },
  { key: "review", label: "Review and download" },
] as const;

export const QUICK_STEPS = [
  { key: "details", label: "Contract details" },
  { key: "addendum", label: "Addendum" },
  { key: "review", label: "Review and download" },
] as const;
export type QuickStep = (typeof QUICK_STEPS)[number]["key"];

export interface Issues {
  ready: boolean;
  missing: { field: string; label: string; section: string }[];
  invalid: { field: string; label: string; message: string; section: string }[];
  clauses: { clause: string; title: string; message: string }[];
  conflicts: { field: string; label: string; current: any; values: any[] }[];
  warnings: { field: string; message: string }[];
}

export interface Progress {
  state: "in_progress" | "ready" | "created" | "changed";
  open_items: number;
  signed_at: string | null;
  changed: number;
}

export interface Draft {
  id: string;
  title: string;
  revision: number;
  updated_at: string;
  data: DraftData;
  issues: Issues;
  progress: Progress;
}

export interface ReviewItem {
  section: "parties" | "property" | "terms" | "addendum";
  key: string;
  label: string;
  value: string;
  target: string;
  multiline: boolean;
  source: null | { label: string; page: number; edited: boolean; excerpt: string | null; match: string | null };
}

export interface Blocker {
  kind: "missing" | "invalid" | "clause" | "conflict" | "fit";
  section: string;
  target: string;
  message: string;
  values?: any[];
}

export interface Review {
  revision: number;
  items: ReviewItem[];
  sections: Record<string, string>;
  blockers: Blocker[];
  warnings: { field: string; message: string }[];
  ready: boolean;
  complete: boolean;
  review_hash: string;
  addendum_pages: number;
  signoff: {
    signed: boolean;
    at: string | null;
    changed: { key: string; label: string; section: string; target: string; before: string; after: string }[];
  };
}

export interface PersonProfile {
  id: string;
  kind: "person" | "company";
  data: Record<string, string>;
  updated_at: string;
}

export interface PropertyProfile {
  id: string;
  data: {
    label: string;
    fields: Record<string, string>;
    furnishing: string;
    utilities: { service: string; provider: string; responsible: string }[];
    keys: { item: string; qty: string }[];
    inventory: { item: string; qty: string; condition: string }[];
    handover_notes: string;
  };
  updated_at: string;
}

export const SECTION_LABEL: Record<string, string> = {
  parties: "People",
  property: "Property",
  terms: "Dates, rent & payment",
  addendum: "Additional terms",
};

export const STEPS = [
  { key: "intake", label: "Documents", short: "Docs" },
  { key: "parties", label: "People", short: "People" },
  { key: "property", label: "Property", short: "Property" },
  { key: "terms", label: "Dates & rent", short: "Terms" },
  { key: "addendum", label: "Additional terms", short: "Terms+" },
  { key: "review", label: "Review & create", short: "Review" },
] as const;
export type StepKey = (typeof STEPS)[number]["key"];

export const SECTION_STEP: Record<string, StepKey> = {
  parties: "parties",
  property: "property",
  terms: "terms",
  addendum: "addendum",
};
