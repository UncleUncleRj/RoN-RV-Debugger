// ---- Mod list: the game's own list of mods (Python: installed.py; docs/debug-sessions.md) -----------------------
// TheModManager's m_mods, an MSVC std::list<ModPackage *> (_Myhead is the sentinel node; _Next of the last node is
// _Myhead again). Every offset comes from rise.pdb through installed.modlist_layout (L); read only, never a call.
// rpc modlist calls it with TheModManager's address.
function readModList(mgr, L) {
  const MAX_MODS = 500, MAX_CHARS = 1000;
  const sky = (s) => {                          // SkyString: m_Data (wchar_t *), m_Length characters
    const d = s.add(L.strData).readPointer();
    const n = s.add(L.strLen).readU32();
    return d.isNull() || !n ? '' : d.readUtf16String(Math.min(n, MAX_CHARS));
  };
  const list = mgr.add(L.mods);
  const head = list.add(L.head).readPointer();
  const n = Math.min(list.add(L.size).readU32(), MAX_MODS);
  const out = [];
  let node = head.add(L.next).readPointer();
  for (let i = 0; i < n && !node.isNull() && !node.equals(head); i++) {
    const m = node.add(L.val).readPointer();
    if (!m.isNull()) {
      out.push({name: sky(m.add(L.title)), local: m.add(L.storage).readS32() === L.localPoint,
                workshopId: m.add(L.workshop).readU64().toString(), enabled: m.add(L.enabled).readU8() !== 0,
                priority: m.add(L.priority).readS32(), path: sky(m.add(L.dir))});
    }
    node = node.add(L.next).readPointer();
  }
  return out;
}
// ---- end of Mod list
