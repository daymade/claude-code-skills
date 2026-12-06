# Video Flip-Through Extraction → Page Stills

Use this pre-pass when the only available source for a physical document (brochure, bound proposal, manual, or signed packet) is a handheld video recording of someone flipping through the pages — often while narrating — rather than individual photos.

The goal is one clean, sharp, unobstructed still per physical page (or spread), verified against the document's own sequence before entering Steps 1–5 of [SKILL.md](../SKILL.md).

## 1. Extract Candidate Frames

Sample dense enough to catch brief pauses between page turns (2 fps is a reliable default for narrated flip-throughs; raise to 3–4 fps for fast flipping):

```bash
mkdir -p work/frames
ffmpeg -hide_banner -loglevel error -i flipthrough.mp4 \
  -vf "fps=2" -q:v 2 work/frames/f_%05d.jpg
```

If the source video is rotated in container metadata, `ffmpeg` auto-rotates decoded frames by default; visually check the first extracted frame to confirm upright orientation.

## 2. Select One Clean Still per Physical Page

Do not pass all frames into rectification. Filter and cluster into one best frame per page:

1. **Reject unusable frames first**:
   - **Motion blur / mid-turn curl**: discard frames captured while a page is still lifting or settling (Laplacian variance / Sobel sharpness helps rank candidates within the same page cluster, but visual inspection decides legibility).
   - **Hand, finger, or pen occlusion**: if a speaker points at a table or holds down a corner, prefer an earlier or later frame from the same pause where the hand moves away; if no single frame is completely clear, record which region is occluded rather than silently guessing obscured text.
   - **Specular glare on glossy stock**: overhead light reflections often shift across adjacent frames as the camera angle drifts — pick the frame where glare misses numbers, tables, and captions.
2. **Deduplicate repeated visits**: speakers frequently flip back to an earlier page to cross-reference a figure or table. Group frames by **visible page content** (headings, page numbers, diagrams), not timestamp order, and keep the sharpest unobstructed frame for each distinct page.
3. **Separate two-page spreads when needed**: if a bound book was filmed open across a gutter, crop or rectify left and right pages separately before Step 2 ordering so small tables remain readable at A4 scale.

## 3. Reconcile Sequence Before Rectification

Inspect a contact sheet of the selected stills (batches of ~6–12 images) and reconcile every page against:

- visible **table of contents / section dividers**;
- printed **page numbers** (catch skipped pages, filmed-twice spreads, or out-of-order returns immediately);
- **two-sided attachments** (front/back of bound survey forms or certificates).

Explicitly note any physical page that was skipped in the video or remained illegible even in the sharpest frame — never fabricate missing pages or numbers.

## 4. Choose Enhancement Path by Page Type

Feed the ordered, deduplicated page stills into the main pipeline:

- **Text, forms, tables, and stamped contracts (matte paper)** → proceed directly to Steps 1–5 of [SKILL.md](../SKILL.md): `photo_to_scan.py --raw` → content-ordered `noteshrink` → `assemble_pdf.py` → mandatory whole-document `make_contact_sheet.py` verification.
- **Glossy, photo-heavy brochures or color-critical pages (charts, product photos, 3D renders)** → run Step 1 perspective rectification (`photo_to_scan.py --raw`, or manual 4-point quad warp when low contrast against a desk triggers `[FULLFRAME-fallback]`), then apply gentle white-balance / contrast cleanup and export lossless or high-quality `.webp`/`.jpg` masters instead of aggressive palette-quantized `noteshrink` (which posterizes photographs and gradients). Still finish with a whole-document contact sheet check across every page before delivery.
