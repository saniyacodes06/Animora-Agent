import json, math, sys
root = sys.argv[1]
a, b = math.sqrt(20), math.sqrt(45)
ell = [[round(a*math.cos(t), 3), round(b*math.sin(t), 3)] for t in (-math.pi/4 + 2*math.pi*k/48 for k in range(49))]
lr = round(a*math.sqrt(1-25/45), 3)
def eq(title, *lines): return {"title": title, "lines": list(lines)}
def card(title, body): return {"title": title, "body": body}
graph = lambda title, curves: {"title": title, "x_label": "x", "y_label": "y", "x_range": [-6, 6], "y_range": [-8, 8], "equal_aspect": True, "curves": curves}
E = {"label": "ellipse", "points": ell}
# (kind, step_ref, visual template, params, narration)
B = [
 ("hook", None, "text_card", card("The trap", "One detail.\nOne trap."),
  "Most students get this question wrong. And it's not because the maths is hard. There's one tiny trap hiding in it. Can you spot it before I do?"),
 ("hook", None, "text_card", card("The question", "Ellipse x²/a² + y²/b² = 1 passes through (4, 3).\nEccentricity is √5/3.\nFind the length of the latus rectum."),
  "Here's the question. An ellipse, x squared over a squared plus y squared over b squared equals 1, passes through the point 4 comma 3. Its eccentricity is root 5 over 3. Find the length of its latus rectum."),
 ("setup", None, "text_card", card("Easy to miss", "a < b"),
  "Wait. There's one more detail, and it's very easy to miss. a is less than b. Hold on to that. It's the whole trap."),
 ("setup", None, "answer_reveal", {"title": "The options", "options": [], "correct": "D"},
  "Four options. A, 4 root 5 by 3. B, 2 root 5. C, 7 root 5 by 3. And D, 8 root 5 by 3."),
 ("answer", None, "answer_reveal", None,
  "Let me save you the suspense. The answer is D. 8 root 5 over 3. So the real question is, why? And why do so many people land on something else?"),
 ("check", None, "equation_build", eq("The usual mistake", r"e^2=1-\frac{b^2}{a^2}", r"\text{(only true when } a>b\text{)}"),
  "Here's the usual mistake. Most of us remember the formulas for a standard ellipse, where a is the bigger one. There, e squared equals 1 minus b squared over a squared."),
 ("check", None, "equation_build", eq("Try it here", r"a<b \Rightarrow \frac{b^2}{a^2}>1", r"e^2=1-\frac{b^2}{a^2}<0", r"\text{impossible!}"),
  "Try that here. b squared over a squared is bigger than 1. So e squared comes out... negative! That's impossible. The formula is telling us something. We picked the wrong axis."),
 ("setup", None, "ellipse", {"title": "A tall ellipse", "a2": 20, "b2": 45},
  "So picture it. With a less than b, the bigger number sits under y squared. The ellipse stands tall, stretched along the y axis. Now b is the semi-major axis, not a."),
 ("step", 1, "equation_build", eq("Step 1: use the point", r"x=4,\ y=3", r"\frac{4^2}{a^2}+\frac{3^2}{b^2}=1"),
  "Step 1. The point 4 comma 3 sits on the ellipse. And every point on a curve must satisfy its equation. So we plug it in. 4 squared is 16. 3 squared is 9."),
 ("step", 1, "equation_build", eq("Equation (1)", r"\frac{16}{a^2}+\frac{9}{b^2}=1 \qquad (1)"),
  "That gives our first equation. 16 over a squared, plus 9 over b squared, equals 1. One equation, two unknowns. We need one more."),
 ("step", 2, "equation_build", eq("Step 2: eccentricity", r"\text{tall ellipse: } e^2=1-\frac{a^2}{b^2}"),
  "Step 2. The eccentricity gives us the second one. Remember, for any ellipse, e is less than 1. For a tall ellipse, the smaller one goes on top. e squared equals 1 minus a squared over b squared."),
 ("step", 2, "equation_build", eq("Equation (2)", r"e^2=\frac{5}{9}", r"\frac{a^2}{b^2}=\frac{9}{9}-\frac{5}{9}", r"\frac{a^2}{b^2}=\frac{4}{9} \qquad (2)"),
  "Square root 5 over 3 and you get 5 over 9. Now write 1 as 9 over 9. Take away 5 over 9, and 4 over 9 is left. So a squared over b squared is 4 over 9."),
 ("step", 2, "text_card", card("Notice", "a² = (4/9) b²"),
  "Notice what that means. a squared is just four ninths of b squared. Once we know b, we know a."),
 ("step", 3, "equation_build", eq("Step 3: combine them", r"\frac{16}{a^2}=\frac{16\cdot 9}{4b^2}=\frac{36}{b^2}"),
  "Step 3. Put that into the first equation. 16 over a squared becomes 16 times 9 over 4 b squared. That's thirty six over b squared."),
 ("step", 3, "equation_build", eq("Solve for b²", r"\frac{36}{b^2}+\frac{9}{b^2}=\frac{45}{b^2}=1", r"b^2=45"),
  "Add the 9 over b squared. Thirty six plus nine is forty five, so 45 over b squared equals 1. That means b squared is 45."),
 ("step", 3, "number_line", {"title": "a² and b²", "x_range": [0, 50], "marks": [{"value": 20, "label": "a² = 20"}, {"value": 45, "label": "b² = 45"}]},
  "And a squared is four ninths of 45, which is 20. So a squared is 20, and b squared is 45. b is bigger, just like the question promised."),
 ("check", 3, "equation_build", eq("Quick check", r"\frac{16}{20}+\frac{9}{45}=\frac{4}{5}+\frac{1}{5}=1"),
  "Quick sanity check with the point. 16 over 20 is 4 over 5. 9 over 45 is 1 over 5. Together, exactly 1. It fits. In an exam, this check takes ten seconds, and it can save you a wrong answer."),
 ("step", 4, "ellipse", {"title": "The latus rectum", "a2": 20, "b2": 45, "show_foci": True, "show_latus_rectum": True},
  "Step 4, the latus rectum. It's the chord through the focus, cutting straight across the ellipse. Since this ellipse stands tall, the chord runs sideways."),
 ("step", 4, "equation_build", eq("Step 4: the formula", r"\text{tall ellipse: } L=\frac{2a^2}{b}", r"\text{not } \frac{2b^2}{a}"),
  "For a tall ellipse, its length is 2 a squared over b. Not 2 b squared over a. See it? That swap is the trap, again."),
 ("step", 4, "equation_build", eq("Plug in", r"L=\frac{2\cdot 20}{\sqrt{45}}=\frac{40}{3\sqrt{5}}"),
  "Plug in. 2 times 20 is 40, over root 45. And root 45 is 3 root 5. So we have 40 over 3 root 5."),
 ("step", 4, "equation_build", eq("Simplify", r"\frac{40}{3\sqrt{5}}\cdot\frac{\sqrt{5}}{\sqrt{5}}", r"=\frac{40\sqrt{5}}{15}", r"L=\frac{8\sqrt{5}}{3}"),
  "Multiply the top and the bottom by root 5. That's 40 root 5 over fifteen, which simplifies to 8 root 5 over 3. Option D."),
 ("check", None, "grid_table", {"title": "Why A is a trap", "header": ["Formula", "Value", "Option"], "rows": [["a²/b (half chord)", "4√5/3", "A"], ["2a²/b (full chord)", "8√5/3", "D, correct"], ["2b²/a (wrong axis)", "9√5", "none"]]},
  "And here's why option A catches so many people. Examiners put it there on purpose. 4 root 5 by 3 is exactly half of our answer. That's a squared over b. Just half the chord. Forget the 2, and boom, you pick A."),
 ("recap", None, "equation_build", eq("The whole method", r"\frac{16}{a^2}+\frac{9}{b^2}=1", r"\frac{a^2}{b^2}=\frac{4}{9}", r"a^2=20,\ b^2=45", r"L=\frac{2a^2}{b}=\frac{8\sqrt{5}}{3}"),
  "Let's stack it all up. The point gives equation 1. The eccentricity, with the small one on top, gives equation 2. Solve them to get 20 and 45. Then 2 a squared over b."),
 ("recap", None, "text_card", card("Your turn", "What if a > b?\nL = ?"),
  "Now your turn. Keep everything the same, but say a is greater than b. Which formulas flip, and what is the latus rectum now? Try it, and I'll see you in the next one."),
]
beats, scenes = [], []
for i, (kind, ref, vis, params, text) in enumerate(B, 1):
    bid = f"b{i:02d}"
    beats.append({"id": bid, "kind": kind, "visual": vis, "step_ref": ref, "formula_refs": [], "on_screen": (params or {}).get("title", "D: 8√5/3"), "narration": text})
    if params is None:  # this beat continues the previous scene
        scenes[-1]["beat_ids"].append(bid)
    else:
        scenes.append({"id": f"s{len(scenes) + 1:02d}", "beat_ids": [bid], "template": vis, "params": params})
d = f"{root}/data/scripts/maths_Main2"
json.dump({"question_id": "maths_Main2", "target_seconds": 300, "final_answer": {"label": "D", "value": None}, "beats": beats}, open(f"{d}/script.json", "w", encoding="utf8"), indent=1, ensure_ascii=False)
json.dump({"question_id": "maths_Main2", "scenes": scenes}, open(f"{d}/scene_plan.json", "w", encoding="utf8"), indent=1, ensure_ascii=False)
w = [len(t.split()) for *_, t in B]
print("beats", len(B), "words", sum(w), "max", max(w), "min", min(w), "est s", round(sum(w)/2.45))
