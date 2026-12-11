// Small fetch wrapper: same-origin cookies, CSRF header, readable errors.

let csrfToken: string | null = null;

export function setCsrf(token: string | null) {
  csrfToken = token;
}

function cookieCsrf(): string | null {
  const m = document.cookie.match(/(?:^|; )gep_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : null;
}

export class ApiError extends Error {
  status: number;
  detail: any;
  constructor(status: number, detail: any) {
    const msg =
      typeof detail === "string"
        ? detail
        : detail?.message || (Array.isArray(detail) ? "Please check the details you entered." : "Something went wrong.");
    super(msg);
    this.status = status;
    this.detail = detail;
  }
}

async function parse(res: Response) {
  const ct = res.headers.get("content-type") || "";
  const body = ct.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    const detail = typeof body === "object" && body ? (body as any).detail ?? body : body;
    if (res.status === 401) window.dispatchEvent(new CustomEvent("auth-expired"));
    throw new ApiError(res.status, detail || res.statusText);
  }
  return body;
}

function headers(json = true): Record<string, string> {
  const h: Record<string, string> = {};
  if (json) h["Content-Type"] = "application/json";
  const t = csrfToken || cookieCsrf();
  if (t) h["X-CSRF-Token"] = t;
  return h;
}

export const api = {
  get: (url: string) => fetch(url, { credentials: "same-origin" }).then(parse),
  post: (url: string, body: unknown = {}) =>
    fetch(url, { method: "POST", credentials: "same-origin", headers: headers(), body: JSON.stringify(body) }).then(parse),
  put: (url: string, body: unknown) =>
    fetch(url, { method: "PUT", credentials: "same-origin", headers: headers(), body: JSON.stringify(body) }).then(parse),
  del: (url: string) =>
    fetch(url, { method: "DELETE", credentials: "same-origin", headers: headers() }).then(parse),
  // Binary download (PDF/DOCX/JSON). Returns the blob and the server's filename.
  async download(url: string, body: unknown | null = {}, method = "POST") {
    const res = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: method === "GET" ? headers(false) : headers(),
      body: method === "GET" ? undefined : JSON.stringify(body),
    });
    if (!res.ok) await parse(res);
    const cd = res.headers.get("content-disposition") || "";
    const m = cd.match(/filename="([^"]+)"/);
    return { blob: await res.blob(), filename: res.headers.get("x-filename") || (m ? m[1] : "download") };
  },
  // Multipart upload with progress (fetch has no upload progress events).
  upload(url: string, form: FormData, onProgress: (pct: number) => void): Promise<any> {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", url);
      xhr.withCredentials = true;
      const t = csrfToken || cookieCsrf();
      if (t) xhr.setRequestHeader("X-CSRF-Token", t);
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
      xhr.onload = () => {
        let body: any = null;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          body = xhr.responseText;
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body);
        else reject(new ApiError(xhr.status, body?.detail ?? body ?? "Upload failed."));
      };
      xhr.onerror = () => reject(new ApiError(0, "The upload failed. Check the connection and try again."));
      xhr.send(form);
    });
  },
};

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
