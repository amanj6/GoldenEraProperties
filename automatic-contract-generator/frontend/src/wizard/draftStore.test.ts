import { describe, expect, it } from "vitest";
import { ApiError } from "../api";
import { DraftStore, SaveFailed } from "./draftStore";
import { threeWay } from "./merge";

// A fake server holding one draft, with switches to make requests fail.
function fakeServer() {
  const srv = {
    draft: { id: "d1", revision: 1, data: { fields: { tenant_name: { v: "A" }, tenant_phone: { v: "1" } }, clauses: [] } } as any,
    failPut: null as null | ApiError | TypeError,
    puts: 0,
    other(edit: (data: any) => void) {
      // another device saves
      const data = JSON.parse(JSON.stringify(srv.draft.data));
      edit(data);
      srv.draft = { ...srv.draft, revision: srv.draft.revision + 1, data };
    },
    api: {
      get: async () => JSON.parse(JSON.stringify(srv.draft)),
      put: async (_url: string, body: any) => {
        srv.puts++;
        if (srv.failPut) throw srv.failPut;
        if (body.revision !== srv.draft.revision) throw new ApiError(409, { message: "changed" });
        srv.draft = { ...srv.draft, revision: srv.draft.revision + 1, data: JSON.parse(JSON.stringify(body.data)) };
        return JSON.parse(JSON.stringify(srv.draft));
      },
    },
  };
  return srv;
}

async function loaded() {
  const srv = fakeServer();
  const store = new DraftStore(srv.api, { debounceMs: 60_000 }); // no autosave during tests
  await store.load("d1");
  return { srv, store };
}

describe("DraftStore saving", () => {
  it("reports saved only after the server accepts", async () => {
    const { srv, store } = await loaded();
    store.update((d) => void (d.fields.tenant_name.v = "B"));
    expect(store.getState().saveState).toBe("dirty");
    await store.flush();
    expect(store.getState().saveState).toBe("saved");
    expect(srv.draft.data.fields.tenant_name.v).toBe("B");
  });

  it("a failed save never says saved and keeps the edits", async () => {
    const { srv, store } = await loaded();
    srv.failPut = new TypeError("Failed to fetch");
    store.update((d) => void (d.fields.tenant_name.v = "B"));
    await expect(store.flush()).rejects.toBeInstanceOf(SaveFailed);
    const s = store.getState();
    expect(s.saveState).toBe("error");
    expect(s.error).toMatch(/connection/i);
    expect(s.draft!.data.fields.tenant_name.v).toBe("B");
    // flushing again retries (it used to do nothing once in the error state)
    srv.failPut = null;
    await store.flush();
    expect(store.getState().saveState).toBe("saved");
    expect(srv.draft.data.fields.tenant_name.v).toBe("B");
  });

  it("does not run a server action when the save failed", async () => {
    const { srv, store } = await loaded();
    srv.failPut = new ApiError(500, "boom");
    store.update((d) => void (d.fields.tenant_name.v = "B"));
    let ran = false;
    await expect(
      store.action(async () => {
        ran = true;
        return srv.draft;
      })
    ).rejects.toBeInstanceOf(SaveFailed);
    expect(ran).toBe(false);
    expect(store.getState().draft!.data.fields.tenant_name.v).toBe("B");
  });

  it("keeps edits typed while a server action runs", async () => {
    const { srv, store } = await loaded();
    const p = store.action(async (rev) => {
      // the user types while the request is in flight
      store.update((d) => void (d.fields.tenant_phone.v = "999"));
      srv.other((d) => void (d.fields.tenant_name.v = "From profile"));
      expect(rev).toBe(1);
      return srv.draft;
    });
    await p;
    const d = store.getState().draft!.data;
    expect(d.fields.tenant_name.v).toBe("From profile");
    expect(d.fields.tenant_phone.v).toBe("999");
    expect(store.getState().saveState).toBe("dirty");
    await store.flush();
    expect(srv.draft.data.fields.tenant_phone.v).toBe("999");
    expect(srv.draft.data.fields.tenant_name.v).toBe("From profile");
  });

  it("merges another device's change to a different field", async () => {
    const { srv, store } = await loaded();
    srv.other((d) => void (d.fields.tenant_phone.v = "555"));
    store.update((d) => void (d.fields.tenant_name.v = "B"));
    await store.flush();
    expect(srv.draft.data.fields.tenant_name.v).toBe("B");
    expect(srv.draft.data.fields.tenant_phone.v).toBe("555");
    expect(store.getState().remoteUpdates).toBe(1);
  });

  it("asks the user when both devices changed the same field, keeping their own value on screen", async () => {
    const { srv, store } = await loaded();
    srv.other((d) => void (d.fields.tenant_name.v = "Theirs"));
    store.update((d) => void (d.fields.tenant_name.v = "Mine"));
    await expect(store.flush()).rejects.toBeInstanceOf(SaveFailed);
    const s = store.getState();
    expect(s.saveState).toBe("conflict");
    expect(s.draft!.data.fields.tenant_name.v).toBe("Mine");
    expect(s.conflicts.map((c) => c.key)).toEqual(["fields.tenant_name.v"]);
    expect(srv.draft.data.fields.tenant_name.v).toBe("Theirs"); // nothing overwritten yet
    await store.resolve({ "fields.tenant_name.v": "mine" });
    expect(srv.draft.data.fields.tenant_name.v).toBe("Mine");
    expect(store.getState().saveState).toBe("saved");
  });

  it("refresh adopts remote changes when nothing is pending", async () => {
    const { srv, store } = await loaded();
    srv.other((d) => void (d.fields.tenant_name.v = "Remote"));
    await store.refresh();
    expect(store.getState().draft!.data.fields.tenant_name.v).toBe("Remote");
    expect(store.getState().saveState).toBe("saved");
  });
});

describe("threeWay", () => {
  it("treats lists as one unit", () => {
    const base = { clauses: [{ id: 1 }] };
    const r = threeWay(base, { clauses: [{ id: 1 }, { id: 2 }] }, { clauses: [] });
    expect(r.conflicts).toHaveLength(1);
  });
  it("ignores identical changes on both sides", () => {
    const r = threeWay({ a: 1 }, { a: 2 }, { a: 2 });
    expect(r.conflicts).toHaveLength(0);
    expect(r.merged).toEqual({ a: 2 });
  });
});
