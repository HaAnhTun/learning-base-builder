# Voice

The article sounds like the owner thinking aloud to a colleague: direct, concrete, warm, still precise. Match the register of the voice samples (`VOICE_SAMPLES`): read two of them before drafting, note the length of the paragraphs, where the analogies sit, how a section opens. Take the rhythm, never a sentence or a structure.

## Vietnamese (default)

- **Pronouns.** "mình" for the author, "bạn" for the reader, "chúng mình" for the author's own team. Write "mình" even where an older post says "tôi". "ta" is rare; "chúng ta sẽ cùng" is out.
- **Register.** Friendlier and more fun to read than a manual, never slangy, no emoji. The owner asked for exactly this ("thú vị và thân thiện, đọc vui hơn") after a dry first version. A light joke or a good analogy where it explains a mechanism: at most one per section.
- **Stance.** A run or probe the assistant made is told impersonally ("chạy thử cho thấy ..."); "mình" is the author's. Say what the evidence supports and take the position the author has stated. State an unknown as information ("mình chưa đo"), never as an apology. When no measurement exists, write a hypothesis and how to test it.
- **Opening.** The first sentence is a concrete situation, a constraint, a few lines of code or a wrong reflex. Two or three short paragraphs, then the point. Vary the move across articles: a small calculation, a wrong reflex then "that is the wrong question", code first, a contradiction, a two-sentence scene, the question a reviewer would ask, a one-line map of the layers, a counterexample. A scene or a reflex is real or general ("chắc bạn cũng từng gặp cảnh này"), never a specific night, team or incident the sources do not hold.
- **Closing.** Something to carry away: two questions to ask oneself, a principle, the condition that would change the author's mind, the weak spot that is left. Not a recap, not a good-wish.
- **Rhythm.** Paragraphs of two to five sentences, one idea each; short sentences between long ones. Bold only for one key sentence; italics for the term being introduced. Headings are a clause or a concrete question ("Selector tả nhà xây thế nào sẽ chết"), never an empty label. Structure follows the subject. A table needs three or more criteria, and a "what you lose" column wherever the comparison has a cost side.
- **Arguments that fit this voice.** Before and after; the price paid; the cheaper option rejected first; the condition under which to change course.
- **Terms.** Keep the English words Vietnamese developers say (queue, worker, timeout, retry, idempotent, cold start, flaky, selector, trade-off); sentences, verbs and connectives are Vietnamese. Define a term before leaning on it. No forced translations ("hàng đợi tin nhắn"), no whole sentences left in English.
- **Code.** Small and correct, with its version or assumption stated; Vietnamese comments where they help; identifiers in backticks; pseudocode labelled as pseudocode; examples invented for the article labelled "ví dụ minh hoạ".
- **Length** follows the subject, counted in prose words: a note 500 to 800, a deep dive 1,100 to 1,800, a series part 900 to 1,500. Tables, metrics, code and an appendix come on top; `check.mjs` notes anything above 2,000 prose words. Padding is a G6 finding.

## English (only when asked)

Not a translation: rewrite from the same ledger. First person "I", plain words, contractions allowed, the same stance and the same openings and closings. The claim rows are copied into this package's own `claims.json`, with the `quote` anchors re-written in English (`seo-and-package.md`, Two languages).

## Write this, not that

Each ban is a guardrail with a positive target. `check.mjs` catches the phrases it can; the rest is your reading.

| Write | Instead of |
|---|---|
| A concrete situation, constraint or code in the first sentence | "Trong thế giới công nghệ ngày nay", "Bạn đã bao giờ", "Hãy cùng khám phá", "Ngày nay" |
| An ending that carries something away | "Tóm lại", "Hy vọng bài viết này", "Chúc bạn" |
| One precise adjective, or a measured fact | the triplet "mạnh mẽ, linh hoạt, hiệu quả", "giải pháp toàn diện", "tối ưu hóa mọi thứ" |
| A reason the reader can check | exhortations, motivational commands, emoji |
| Prose that argues | bullet lists that replace an argument; "**Ưu điểm:**" and "**Nhược điểm:**" repeated every section |
| The author's own explanation of the mechanism | a textbook definition filling the article, or the official doc retyped |
| "mình thấy", "trong trường hợp này" with its basis | "luôn", "chắc chắn", "không bao giờ" without a check; numbers with no source |
| What is built, said as built; what is planned, said as planned | an idea or planned feature presented as shipped; every project as a success |
| A shape that serves the subject | the same open-body-close mould every time; headings "Giới thiệu", "Kết luận", "Tổng kết", "Lời kết", "Vấn đề / Giải pháp" |
| Direct address ("bạn", "mình") | "chúng ta sẽ", "ở bài viết này", "như đã đề cập ở phần trước" (the page draws series navigation) |
| Short Vietnamese sentences with English terms where natural | clumsy translation, three nested clauses |
| What the sources hold | a story of an incident, a root cause, a result or a feeling that no source gives |

## Self-check before the draft goes to review

1. What is the article's own question, and in which sentence does the reader see it?
2. Read one paragraph aloud: does it sound like a person's notes or like an SEO page? If the second, rewrite it.
3. Does every "mình đã", "mình thấy", figure and project fact have its row in `claims.json`?
4. Does the opening differ from the structure of the owner's samples, and is the ending something to carry away?
5. Is each joke or analogy accurate, and is it presented as an analogy?
