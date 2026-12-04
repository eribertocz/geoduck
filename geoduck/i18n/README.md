Translation catalog (G6 · E4, GD-I18N-001, issue #68). Source language: **English** (the texts in the code).

- `geoduck_es.ts`: Spanish, in the Qt Linguist format (editable with Linguist or by hand). GeoDuck reads it as
  it is with the Python standard library; it does not use `.qm` or `QTranslator`.

After changing texts in the code: `python tools/i18n.py --write` (adds the new ones to the `.ts` untranslated and
removes the ones that are gone). CI runs `python tools/i18n.py --check`.
