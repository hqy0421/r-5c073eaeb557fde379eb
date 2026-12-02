# FolioImpose

A desktop workbench for imposing an approved manuscript into nested single-fold booklets. The bundled job and artwork are synthetic. The app uses Python 3.11 and the standard library. Install Tk with your Python distribution if it is packaged separately (for example, `python3-tk` on Debian). Run from the repository root.

```text
python -B -m folioimpose
python -B -m unittest discover -s tests -v
```

A graphical desktop is required for the app. The tests run without a display or network.

## Review and release the sample

1. Select **Tide Window** in the approved manuscript. It belongs to signature 1, sheet 2, front right. Switch to **Back** and **Folded** to inspect the reverse and the binding order.
2. Switch to **Folded** and choose **Read folded proof** for signature 1. Turn the hand-folded proof in folded order and record the printed logical page on every leaf; enter 0 (or use **Tail blank (0)**) for each tail blank. The dialog names the actual sheet, side and panel of every leaf so the reading is checked against the real position. A skipped page, repeated page, front/back misread or misplaced blank stops the reading at its first break: choose **Resume from break leaf** and re-check from that leaf. Then read signature 2, whose five tail slots must each be recorded as blanks.
3. Use **Sign signature** for signature 1 and signature 2. Signing is refused without a complete reading of the current proof; the approval embeds the reading evidence. The latter signature contains logical pages 9–11 followed by five padding slots.
4. Select logical page 3 and use **Replace selected page** with `samples/tide-window-r2.json`. Page 3 remains in front right on the second sheet. Signature 1 requires a new proof and a new folded reading. Signature 2 keeps its approval. **Proof history** opens the original signed artwork and paper geometry, including its embedded reading. **Reading log** lists every reading — complete readings, interrupted readings and their first break, and readings left over from superseded paper or fold settings. **Current layout** returns to the live project.
5. Re-read and sign signature 1 again, review **Preflight**, then choose **Export press package**. The resulting ZIP contains artwork in `imposed.ps` and the associated signed geometry, including each folded reading, in `manifest.json`. Save the working state with **Save as** and reopen the JSON project later.
6. The alternate material `samples/wide-tide-map-r3.json` exceeds its printable panel and causes preflight to block approval and export. **Paper & fold** lets you change dimensions, edge allowance, device turnover and signature capacity.

## Project and press conventions

- V1 JSON projects embed the logical pages, current stock, signed history and the active approval digests. `samples/field-notes-v1-proof-history.json` is a V1 fixture with an active signature 2 proof and a superseded signature 1 proof after changing p03 to r2.
- The device convention starts with the laid-flat front face, origin at top left. Long turnover uses a vertical flip axis. Short turnover uses the horizontal flip axis, so viewing the reverse uses swapped slots and 180° artwork rotation relative to long turnover.
- Printed artwork is synthetic printable ASCII. The PostScript emits each sheet's front then back at media size. Feed orientation follows the manifest's turnover setting. Review duplex and media setup with the press operator.
- The sheet's fold bisects the stock. Trim is centered in the printable half after accounting for the outside allowance. The manifest uses top-left millimetres. PostScript converts them to bottom-left coordinates in printer points.
- Each binding slot appears once on a physical side. Unused end slots are padding. An edit invalidates each changed signature until it is signed again. The last approved artwork remains available in proof history, including after saving and reopening.
- A hand-folded proof is read leaf by leaf in folded turning order; `folded_leaves` resolves each leaf to its actual sheet, side and panel. Tail blanks are leaves too and must be reported explicitly with 0. The first departure from the expected order is recorded as a break classified as `skip`, `duplicate`, `misread` or `blank`; the accepted observations before it are kept and the reader must resume from the break leaf. Filling every slot is never evidence by itself — an adjacent swap still breaks at the first misread leaf and requires a re-check from there.
- Each reading is bound to the layout digest of the proof it was taken from. Changing paper, turnover, capacity or pages invalidates it for signing and preflight, but the record stays in the reading log, where superseded readings still open with their original break point. A signature can only be signed when the latest reading for its current digest is complete; the approval stores that reading, and the press manifest repeats it. V1 projects without readings still open, and preflight asks for a fresh reading before those signatures can be released.
