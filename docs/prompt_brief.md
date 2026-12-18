# Prompt brief: JEE explainer video pipeline

This file is for asking Claude to improve our two prompts. It holds everything the prompts must
work with: the input, the output shapes, the checks the output must pass, the current prompts, and
one hand-written example of the output we want. Everything below is copied from the real files.

## 1. What we are making

A ~5 minute narrated explainer video for one JEE question (physics, chemistry or maths). Two LLM
calls per question write the plan; everything after that is code:

1. **Script call:** question record in, `script.json` out: a list of *beats*. A beat is one idea,
   10 to 15 seconds of narration, plus a short on-screen label and the kind of visual it needs.
2. **Scene plan call:** the beats in, `scene_plan.json` out: groups beats into *scenes* and fills in
   the parameters of one fixed Manim template per scene.
3. Code then checks both (gates G1 and G2 below), voices each beat with TTS, fits each scene's length
   to the audio, renders with Manim and joins the video.

If a gate fails, one repair call gets the issues and fixes only the flagged parts (repair prompts in
section 5). If the repair also fails, the question goes to a human.

**Targets:** 300 seconds, about 700 to 750 words of narration (2.3 to 2.6 words per second, +/- 8%).
**Tone:** a tutor talking to one student, not a textbook. Hook first, answer early, a visual change
every 10 to 15 seconds, recap and a small challenge at the end.
**Models:** easy and medium questions use Claude Haiku 5.5 (cheap, low reasoning effort); hard ones
use Claude Sonnet 5.5. Prompts must work well on Haiku, so they must be clear and not too long.
**Cost matters:** questions are run in parallel, and a failed first try costs a repair call.

## 2. Input: one question record

The script prompt gets the whole record as JSON (`{{record}}`), the steps as a numbered list
(`{{steps}}`) and the answer (`{{answer}}`). The steps are the method: the script explains them but must
not add new solution steps. Example (maths_Main2):
```json
{
  "id": "maths_Main2",
  "paper": "JEE Main 2nd Apr 2026 Shift 1",
  "question_number": 10,
  "subject": "maths",
  "exam": "main",
  "difficulty": "medium",
  "difficulty_source": "human",
  "text": "Let the ellipse x2/a2 + y2/b2 = 1, a < b, pass through (4, 3) and have eccentricity √5/3. Then the length of its latus rectum is:",
  "text_source": "source_pdf",
  "formulas": [],
  "options": [
    {
      "label": "A",
      "text": "4√5/3"
    },
    {
      "label": "B",
      "text": "2√5"
    },
    {
      "label": "C",
      "text": "7√5/3"
    },
    {
      "label": "D",
      "text": "8√5/3"
    }
  ],
  "answer": {
    "label": "D",
    "value": null
  },
  "steps": [
    "Point on ellipse: 16/a2 + 9/b2 = 1 (equation 1).",
    "Eccentricity: e2 = 1 − a2/b2 = 5/9, so a2/b2 = 4/9 (equation 2).",
    "Solve (1) and (2): a2 = 20 and b2 = 45.",
    "Since a < b, the major axis is along y, so latus rectum L = 2a2/b = 40/√45 = 8√5/3. Answer: D."
  ],
  "figure": {
    "present": false,
    "path": null,
    "description": null
  },
  "notes": ""
}
```

Question record schema:
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "question.schema.json",
  "version": "1",
  "title": "JEE question record v1 (master document section 3.2)",
  "type": "object",
  "required": ["id", "subject", "exam", "difficulty", "text", "answer", "steps"],
  "properties": {
    "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]+$"},
    "paper": {"type": "string"},
    "question_number": {"type": "integer"},
    "subject": {"enum": ["maths", "physics", "chemistry"]},
    "exam": {"enum": ["main", "advanced"]},
    "difficulty": {"enum": ["easy", "medium", "hard"]},
    "difficulty_source": {"enum": ["human", "tagger"]},
    "text": {"type": "string", "minLength": 1},
    "options": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["label", "text"],
        "properties": {"label": {"type": "string", "minLength": 1}, "text": {"type": "string"}}
      }
    },
    "answer": {
      "type": "object",
      "properties": {
        "label": {"type": ["string", "null"]},
        "value": {"type": ["number", "null"]},
        "tolerance": {"type": "number", "minimum": 0}
      }
    },
    "steps": {
      "type": "array",
      "minItems": 1,
      "items": {"type": "string", "pattern": "\\S"}
    },
    "formulas": {"type": "array", "items": {"type": "string"}},
    "figure": {
      "type": "object",
      "required": ["present"],
      "properties": {
        "present": {"type": "boolean"},
        "path": {"type": ["string", "null"]},
        "description": {"type": ["string", "null"]}
      }
    },
    "text_source": {"enum": ["source_pdf", "rewritten"]},
    "notes": {"type": "string"}
  }
}
```
## 3. Output shapes

### 3.1 script.json
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "script.schema.json",
  "version": "1",
  "title": "script.json (master document section 8.1)",
  "type": "object",
  "required": ["final_answer", "beats"],
  "properties": {
    "question_id": {"type": "string"},
    "config": {"type": "string"},
    "target_seconds": {"type": "number"},
    "final_answer": {
      "type": "object",
      "properties": {
        "label": {"type": ["string", "null"]},
        "value": {"type": ["number", "null"]}
      }
    },
    "beats": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/beat"}}
  },
  "$defs": {
    "beat": {
      "type": "object",
      "required": ["id", "kind", "narration", "on_screen", "visual", "step_ref", "formula_refs"],
      "properties": {
        "id": {"type": "string"},
        "kind": {"enum": ["hook", "setup", "step", "formula", "check", "answer", "recap"]},
        "narration": {"type": "string", "minLength": 1},
        "on_screen": {"type": "string"},
        "visual": {
          "enum": [
            "text_card",
            "equation_build",
            "diagram_free_body",
            "graph_line",
            "number_line",
            "ellipse",
            "grid_table",
            "answer_reveal"
          ]
        },
        "step_ref": {"type": ["integer", "null"], "minimum": 1},
        "formula_refs": {"type": "array", "items": {"type": "string"}},
        "word_count": {"type": "integer"}
      }
    }
  }
}
```

`kind` says what the beat does (hook, setup, step, formula, check, answer, recap). `visual` is a hint
for the scene plan. `step_ref` is the record step the beat explains, or null for hook, options,
answer and recap beats. `formula_refs` lists record formulas the beat uses.

### 3.2 scene_plan.json
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "version": "v1",
  "title": "scene_plan.json (master document 8.2)",
  "type": "object",
  "required": ["scenes"],
  "properties": {
    "question_id": {"type": "string"},
    "scenes": {
      "type": "array",
      "minItems": 1,
      "items": {"$ref": "#/$defs/scene"}
    }
  },
  "$defs": {
    "scene": {
      "type": "object",
      "required": ["id", "beat_ids", "template", "params"],
      "properties": {
        "id": {"type": "string", "pattern": "^s[0-9]{2}$"},
        "beat_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "template": {"type": "string"},
        "params": {"type": "object"},
        "duration_hint_seconds": {"type": "number"}
      }
    }
  }
}
```

Code fills `duration_hint_seconds` from the audio, so the model only gives `id`, `beat_ids`,
`template` and `params`. Before planning, code splits any beat longer than 25 seconds at sentence
ends, so the plan prompt may see ids like `b07a`, `b07b`.

### 3.3 Scene templates (the catalogue)

The only visuals that exist. `params` must match the schema exactly (no extra keys);
`text_limits` is [characters per line, max lines] for each text field.
```json
{
  "version": "v1",
  "note": "Master document 8.3. Each template: the Manim class that draws it, a parameter schema (G2 rejects anything outside it), and text limits [chars_per_line, max_lines] per text field. Paths use [] for every array item.",
  "templates": {
    "text_card": {
      "class": "TextCard",
      "use_for": "A title and a few lines of plain text: hooks, setup facts, checks, recaps.",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "title",
          "body"
        ],
        "properties": {
          "title": {
            "type": "string",
            "minLength": 1
          },
          "body": {
            "type": "string"
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ],
        "body": [
          42,
          6
        ]
      }
    },
    "equation_build": {
      "class": "EquationBuild",
      "use_for": "One to five LaTeX lines written one after another (a derivation). Lines are LaTeX math without $ signs.",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "lines"
        ],
        "properties": {
          "title": {
            "type": "string"
          },
          "lines": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": {
              "type": "string",
              "minLength": 1
            }
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ],
        "lines[]": [
          60,
          1
        ]
      }
    },
    "diagram_free_body": {
      "class": "FreeBody",
      "use_for": "A labelled box with up to six labelled force arrows. angle_deg: 0 = right, 90 = up, 180 = left, 270 = down.",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "body_label",
          "forces"
        ],
        "properties": {
          "title": {
            "type": "string"
          },
          "body_label": {
            "type": "string",
            "minLength": 1
          },
          "forces": {
            "type": "array",
            "minItems": 1,
            "maxItems": 6,
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": [
                "label",
                "angle_deg"
              ],
              "properties": {
                "label": {
                  "type": "string",
                  "minLength": 1
                },
                "angle_deg": {
                  "type": "number",
                  "minimum": 0,
                  "maximum": 360
                }
              }
            }
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ],
        "body_label": [
          10,
          1
        ],
        "forces[].label": [
          14,
          1
        ]
      }
    },
    "graph_line": {
      "class": "GraphLine",
      "use_for": "Axes with one or two curves given as (x, y) points (no formulas). All points must lie inside the ranges.",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "x_label",
          "y_label",
          "x_range",
          "y_range",
          "curves"
        ],
        "properties": {
          "title": {
            "type": "string"
          },
          "equal_aspect": {
            "type": "boolean",
            "description": "Same scale on both axes, for true shapes (circles, ellipses); points may then go in any drawing order, so a closed curve is allowed"
          },
          "x_label": {
            "type": "string"
          },
          "y_label": {
            "type": "string"
          },
          "x_range": {
            "type": "array",
            "items": {
              "type": "number"
            },
            "minItems": 2,
            "maxItems": 2
          },
          "y_range": {
            "type": "array",
            "items": {
              "type": "number"
            },
            "minItems": 2,
            "maxItems": 2
          },
          "curves": {
            "type": "array",
            "minItems": 1,
            "maxItems": 2,
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": [
                "label",
                "points"
              ],
              "properties": {
                "label": {
                  "type": "string"
                },
                "points": {
                  "type": "array",
                  "minItems": 2,
                  "maxItems": 60,
                  "items": {
                    "type": "array",
                    "items": {
                      "type": "number"
                    },
                    "minItems": 2,
                    "maxItems": 2
                  }
                }
              }
            }
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ],
        "x_label": [
          16,
          1
        ],
        "y_label": [
          16,
          1
        ],
        "curves[].label": [
          16,
          1
        ]
      }
    },
    "number_line": {
      "class": "NumberLineScene",
      "use_for": "A number line with marked values and up to three intervals (ranges, inequalities).",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "x_range"
        ],
        "properties": {
          "title": {
            "type": "string"
          },
          "x_range": {
            "type": "array",
            "items": {
              "type": "number"
            },
            "minItems": 2,
            "maxItems": 2
          },
          "marks": {
            "type": "array",
            "maxItems": 6,
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": [
                "value",
                "label"
              ],
              "properties": {
                "value": {
                  "type": "number"
                },
                "label": {
                  "type": "string"
                }
              }
            }
          },
          "intervals": {
            "type": "array",
            "maxItems": 3,
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": [
                "from",
                "to"
              ],
              "properties": {
                "from": {
                  "type": "number"
                },
                "to": {
                  "type": "number"
                },
                "include_from": {
                  "type": "boolean"
                },
                "include_to": {
                  "type": "boolean"
                },
                "label": {
                  "type": "string"
                }
              }
            }
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ],
        "marks[].label": [
          10,
          1
        ],
        "intervals[].label": [
          18,
          1
        ]
      }
    },
    "grid_table": {
      "class": "GridTable",
      "use_for": "A small table (2 to 4 columns, up to 6 rows), e.g. comparing options or listing values.",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "header",
          "rows"
        ],
        "properties": {
          "title": {
            "type": "string"
          },
          "header": {
            "type": "array",
            "minItems": 2,
            "maxItems": 4,
            "items": {
              "type": "string"
            }
          },
          "rows": {
            "type": "array",
            "minItems": 1,
            "maxItems": 6,
            "items": {
              "type": "array",
              "minItems": 2,
              "maxItems": 4,
              "items": {
                "type": "string"
              }
            }
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ],
        "header[]": [
          18,
          1
        ],
        "rows[][]": [
          22,
          1
        ]
      }
    },
    "ellipse": {
      "class": "EllipseScene",
      "use_for": "An ellipse x²/a² + y²/b² = 1 drawn to scale from a² and b² (give the numbers, not points). Our code draws the curve, labels the axes with √a² and √b², and can mark the foci and the latus rectum.",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "a2",
          "b2"
        ],
        "properties": {
          "title": {
            "type": "string"
          },
          "a2": {
            "type": "number",
            "exclusiveMinimum": 0
          },
          "b2": {
            "type": "number",
            "exclusiveMinimum": 0
          },
          "show_foci": {
            "type": "boolean"
          },
          "show_latus_rectum": {
            "type": "boolean"
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ]
      }
    },
    "answer_reveal": {
      "class": "AnswerReveal",
      "use_for": "The final answer. Give only an optional title: our code fills the options and the correct answer from the question record.",
      "params": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "options",
          "correct"
        ],
        "properties": {
          "title": {
            "type": "string"
          },
          "options": {
            "type": "array",
            "maxItems": 5,
            "items": {
              "type": "object",
              "additionalProperties": false,
              "required": [
                "label",
                "text"
              ],
              "properties": {
                "label": {
                  "type": "string"
                },
                "text": {
                  "type": "string"
                }
              }
            }
          },
          "correct": {
            "type": "string",
            "minLength": 1
          }
        }
      },
      "text_limits": {
        "title": [
          36,
          1
        ],
        "options[].text": [
          44,
          1
        ]
      }
    }
  }
}
```

## 4. Checks the output must pass

### Gate G1 (script), in `gates/script_gate.py`
1. `final_answer.label` (MCQ) or `value` (numeric) matches the record's answer.
2. Every step number appears as `step_ref` in at least one beat; `step_ref` values are valid and
   never go down from one beat to the next.
3. Every formula in the record appears in some beat (whitespace ignored).
4. Total narration words within the range (target seconds x 2.3..2.6, +/- 8%).
5. `kind` and `visual` are from the allowed lists.
6. No links (http, www.), no "@", no runs of 7+ digits, no leaked prompt text.
6b. `on_screen` is at most 6 words and does not repeat the narration.
7. **Numbers rule:** every number (digits) in the narration must appear in the question text, the
   options or the steps, or be 1 to 10. This catches made-up values.
8. Beat ids are b01, b02, ... in order.
Plus: the JSON must match `script.schema.json`.

**Open problem with rule 7:** explaining a step naturally uses intermediate numbers (for example
"20 + 16 = 36") that are not written in the steps, so the gate fails. In the hand-written example we
spelled such numbers as words ("thirty six"), which the gate does not read. We want the prompt to
handle this deliberately; suggestions welcome (we may also relax the rule in code).

### Gate G2 (scene plan), in `gates/scene_gate.py`
1. JSON matches `scene_plan.schema.json`; scene ids s01, s02, ... in order.
2. Every beat is covered exactly once, in script order.
3. Each template exists; `params` match its schema; text fits its `text_limits`.
4. Template-specific: graph points inside the ranges and in increasing x (unless `equal_aspect`);
   number-line marks inside the range; table rows as wide as the header; LaTeX lines with balanced
   braces and no `$`; `answer_reveal.correct` is one of the option labels.
5. Each scene 2 to 25 seconds long, and all scenes sum to the target +/- 8%.
6. A text_card body must not repeat its narration word for word.
7. A one-line text_card must not be held more than 15 seconds.
8. Exactly one answer_reveal scene (it holds both the options beat and the answer beat).
9. Two neighbouring scenes must not have the same title.

## 5. Current prompts (word for word)

Placeholders in double braces are filled by code: `{{record}}` question JSON, `{{steps}}` numbered steps,
`{{answer}}` the answer, `{schema}` the output schema, `{kinds}` / `{visuals}` allowed values,
`{min_words}` / `{max_words}` word range, `{target_seconds}`, `{wps_min}` / `{wps_max}`,
`{beats}` the beats as JSON, `{catalogue}` the template list, `{min_seconds}` / `{max_seconds}`
scene length, `{question}` question summary, `{issues}` gate issues, `{script}` / `{plan}` the
output being repaired (all written `{{name}}` in the files). Single braces, as in LaTeX, are left alone.

### 5.1 Script prompt (`prompts/script_v2.txt`)

```text
TASK: WRITE_SCRIPT (prompt script_v2)

You write the narration script for a short explainer video that solves one JEE question. You are a
tutor talking to one student, not a textbook. The video must not feel like a lecture: it is a run of
short wins, with something new on screen every 10 to 15 seconds.
The question, its answer and its worked steps are given below. They are correct. Do not solve the
question again and do not change the method.

QUESTION RECORD
{{record}}

NUMBERED STEPS (step_ref uses these numbers)
{{steps}}

TARGET
- Target duration: {{target_seconds}} seconds.
- Total narration across all beats: between {{min_words}} and {{max_words}} words
  ({{wps_min}} to {{wps_max}} words per second). Count the words before you answer.

SHAPE OF THE VIDEO (in this order; beats without a step have "step_ref": null)
a. Hook, first 15 to 20 seconds: why this question catches students, or the trap hiding in it. Never
   open with a definition, a title or "in this video".
b. The question, then any easy-to-miss condition in it that the solution depends on.
c. The options, read once (MCQ), then the answer straight away (a beat of kind "answer"), well inside
   the first minute. The rest of the video earns that answer.
d. The common wrong approach, shown failing (kind "check"), when the record's steps make the mistake
   clear. Skip it if they do not.
e. The steps, in the record's order. Explain each step, do not just read it: say why it is done and
   what it gives. Split a step over several beats when it has more than one idea.
f. Optional: why a tempting wrong option is wrong, using values from the record.
g. Recap: the key results, stacked (kind "recap").
h. A one-line challenge for the student to try (kind "recap"), for example the same question with one
   condition changed. Do not solve it.

RULES
1. The record's steps are the method: do not add new solution steps or change the method. Every step
   number must appear as "step_ref" in at least one beat, and step_ref values never go down from one
   beat to the next. Explaining a step (why, what it means, a sanity check) is not a new step.
2. Each formula in the record's "formulas" list that the solution uses must appear, written exactly
   as in the record, in the "formula_refs" of at least one beat.
3. "final_answer" must equal the record's answer: {{answer}}.
4. Do not say any number that is not in the question text, the options or the steps. Small counting
   numbers 1 to 10 are allowed. If a value is needed, it must already be written in a step.
5. Narration length must fit the word range above (2.3 to 2.6 words per second of target duration).
   Each beat is one idea, 25 to 40 words (about 10 to 15 seconds). Never more than 55 words.
9. Talk like a tutor: short sentences, direct address ("Notice what happened here."), real questions
   to the student, contrast ("Not this. This."). There are no emotion tags: use punctuation for
   rhythm. A full stop or a question mark before a key result gives a natural pause.
10. "on_screen" shows what is NOT said: a short label, formula or number, at most 6 words. Never copy
    a narration sentence onto the screen.
6. Each beat has exactly one "kind" from: {{kinds}}
   and exactly one "visual" from: {{visuals}}.
7. Reply with JSON only, following the schema below. No text before or after the JSON.
8. Plain spoken English. No links, no email addresses, no phone numbers, no markdown.

Other details:
- Beat ids are "b01", "b02", ... in order.
- "on_screen" is a short label, formula or number, at most 6 words (may be an empty string).
- "formula_refs" is a list (may be empty).

OUTPUT SCHEMA
{{schema}}
```

### 5.2 Scene plan prompt (`prompts/scene_plan_v2.txt`)

```text
TASK: PLAN_SCENES (prompt scene_plan_v2)

You plan the visuals for a short explainer video that solves one JEE question. The narration is
already written and split into beats. For each beat, choose a template from the catalogue and fill its
parameters. Our code draws the scenes from your parameters with Manim. You never write code.

QUESTION
{{question}}

BEATS (in order; "seconds" is the spoken length; "visual" and "on_screen" are the script writer's hints)
{{beats}}

TEMPLATE CATALOGUE (the only templates; params must follow params_schema exactly, no extra keys)
{{catalogue}}

RULES
1. One scene per visual topic, not per beat. Neighbouring beats that build the same formula or show the
   same diagram share one scene (for example one equation_build with more lines), as long as the scene
   stays within the length limits. A beat shorter than {{min_seconds}} seconds always joins a neighbour.
   Every scene has its own title: two neighbouring scenes never share a title.
2. Every beat appears in exactly one scene, in the same order as above. List them in "beat_ids".
3. A scene may not be longer than {{max_seconds}} seconds (sum of its beats' seconds) or shorter than
   {{min_seconds}} seconds.
4. Scene ids are "s01", "s02", ... in order.
5. Use the beat's "visual" hint as the template unless another template clearly shows the idea better.
6. Text must fit the text_limits: [characters per line, max lines]. The screen shows what is not said:
   a short label, formula or number (about 6 words at most). Never copy a narration sentence onto the
   screen. A text_card with a single line may last at most 15 seconds.
7. equation_build lines are LaTeX math without $ signs, for example "a = \\frac{F}{m}". Use only standard
   LaTeX math commands. Copy formulas from "on_screen" and "formula_refs"; do not invent new values.
8. graph_line and number_line: use only values that appear in the beats. All points inside the ranges,
   points in increasing x order. For a true shape (circle, ellipse) set "equal_aspect": true; the points
   may then go round the shape in drawing order.
9. answer_reveal: give only a "title" if you like, and set "options": [] and "correct": "-". Our code
   fills in the real options and answer. Use exactly one answer_reveal scene, so the options appear once.
   If the script reads the options and then gives the answer, put both beats in that one scene: the
   options build up while they are read, and the answer is highlighted when its beat starts.
10. Do not set "duration_hint_seconds"; our code sets it.
11. Reply with JSON only, following the schema below. No text before or after the JSON.

OUTPUT SCHEMA
{{schema}}
```

### 5.3 Script repair prompt (`prompts/script_repair_v1.txt`)

```text
TASK: REPAIR_SCRIPT (prompt script_repair_v1)

An automatic checker found problems in a narration script for a JEE explainer video.
Fix only the problems listed. Keep everything else as it is.

QUESTION RECORD (correct; do not change the method)
{{record}}

NUMBERED STEPS
{{steps}}

CURRENT SCRIPT
{{script}}

PROBLEMS FOUND (target is a beat id, "final_answer", or "script" for the whole script)
{{issues}}

HOW TO ANSWER
- Return JSON only: {"final_answer": {...}, "beats": [ ...changed beats only... ]}.
- Return only beats you changed, each in full, with its existing id. Do not add, remove or renumber beats.
- For a problem on a beat id, change that beat. For a "script" problem, change the fewest existing beats
  needed to fix it.
- Include "final_answer" only if it is listed as a problem. It must equal: {{answer}}.
- Total narration must stay between {{min_words}} and {{max_words}} words.
- All the original rules still hold: steps in order, no new steps, formulas written exactly as in the
  record, no numbers that are not in the question, options or steps (1 to 10 allowed), allowed kinds
  {{kinds}}, allowed visuals {{visuals}}, plain English, no links, emails or phone numbers.

BEAT SCHEMA
{{schema}}
```

### 5.4 Scene plan repair prompt (`prompts/scene_plan_repair_v1.txt`)

```text
TASK: REPAIR_SCENE_PLAN (prompt scene_plan_repair_v1)

An automatic checker found problems in a scene plan for a JEE explainer video.
Fix only the problems listed. Keep everything else as it is.

QUESTION
{{question}}

BEATS (in order; "seconds" is the spoken length)
{{beats}}

TEMPLATE CATALOGUE (the only templates; params must follow params_schema exactly, no extra keys)
{{catalogue}}

CURRENT PLAN
{{plan}}

PROBLEMS FOUND (target is a scene id, or "plan" for the whole plan)
{{issues}}

HOW TO REPLY
- If any problem has target "plan": return the whole corrected plan, {"scenes": [ ...all scenes... ]}.
- Otherwise return only the scenes you changed, each in full with its existing id: {"scenes": [ ... ]}.
- All the original rules still hold: every beat in exactly one scene, in order; scenes {{min_seconds}} to
  {{max_seconds}} seconds; ids s01, s02, ...; text within text_limits; equation_build lines are LaTeX
  without $ signs; answer_reveal gets "options": [] and "correct": "-" (our code fills them); no
  "duration_hint_seconds".
- Reply with JSON only, following the schema below.

OUTPUT SCHEMA
{{schema}}
```

## 6. Example of the output we want (hand-written, maths_Main2)

This passed both gates and made the video we liked: 24 beats,
730 words, 23 scenes.

### 6.1 script.json
```json
{
  "question_id": "maths_Main2",
  "target_seconds": 300,
  "final_answer": {
    "label": "D",
    "value": null
  },
  "beats": [
    {
      "id": "b01",
      "kind": "hook",
      "visual": "text_card",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "The trap",
      "narration": "Most students get this question wrong. And it's not because the maths is hard. There's one tiny trap hiding in it. Can you spot it before I do?"
    },
    {
      "id": "b02",
      "kind": "hook",
      "visual": "text_card",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "The question",
      "narration": "Here's the question. An ellipse, x squared over a squared plus y squared over b squared equals 1, passes through the point 4 comma 3. Its eccentricity is root 5 over 3. Find the length of its latus rectum."
    },
    {
      "id": "b03",
      "kind": "setup",
      "visual": "text_card",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "Easy to miss",
      "narration": "Wait. There's one more detail, and it's very easy to miss. a is less than b. Hold on to that. It's the whole trap."
    },
    {
      "id": "b04",
      "kind": "setup",
      "visual": "answer_reveal",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "The options",
      "narration": "Four options. A, 4 root 5 by 3. B, 2 root 5. C, 7 root 5 by 3. And D, 8 root 5 by 3."
    },
    {
      "id": "b05",
      "kind": "answer",
      "visual": "answer_reveal",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "D: 8√5/3",
      "narration": "Let me save you the suspense. The answer is D. 8 root 5 over 3. So the real question is, why? And why do so many people land on something else?"
    },
    {
      "id": "b06",
      "kind": "check",
      "visual": "equation_build",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "The usual mistake",
      "narration": "Here's the usual mistake. Most of us remember the formulas for a standard ellipse, where a is the bigger one. There, e squared equals 1 minus b squared over a squared."
    },
    {
      "id": "b07",
      "kind": "check",
      "visual": "equation_build",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "Try it here",
      "narration": "Try that here. b squared over a squared is bigger than 1. So e squared comes out... negative! That's impossible. The formula is telling us something. We picked the wrong axis."
    },
    {
      "id": "b08",
      "kind": "setup",
      "visual": "ellipse",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "A tall ellipse",
      "narration": "So picture it. With a less than b, the bigger number sits under y squared. The ellipse stands tall, stretched along the y axis. Now b is the semi-major axis, not a."
    },
    {
      "id": "b09",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 1,
      "formula_refs": [],
      "on_screen": "Step 1: use the point",
      "narration": "Step 1. The point 4 comma 3 sits on the ellipse. And every point on a curve must satisfy its equation. So we plug it in. 4 squared is 16. 3 squared is 9."
    },
    {
      "id": "b10",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 1,
      "formula_refs": [],
      "on_screen": "Equation (1)",
      "narration": "That gives our first equation. 16 over a squared, plus 9 over b squared, equals 1. One equation, two unknowns. We need one more."
    },
    {
      "id": "b11",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 2,
      "formula_refs": [],
      "on_screen": "Step 2: eccentricity",
      "narration": "Step 2. The eccentricity gives us the second one. Remember, for any ellipse, e is less than 1. For a tall ellipse, the smaller one goes on top. e squared equals 1 minus a squared over b squared."
    },
    {
      "id": "b12",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 2,
      "formula_refs": [],
      "on_screen": "Equation (2)",
      "narration": "Square root 5 over 3 and you get 5 over 9. Now write 1 as 9 over 9. Take away 5 over 9, and 4 over 9 is left. So a squared over b squared is 4 over 9."
    },
    {
      "id": "b13",
      "kind": "step",
      "visual": "text_card",
      "step_ref": 2,
      "formula_refs": [],
      "on_screen": "Notice",
      "narration": "Notice what that means. a squared is just four ninths of b squared. Once we know b, we know a."
    },
    {
      "id": "b14",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 3,
      "formula_refs": [],
      "on_screen": "Step 3: combine them",
      "narration": "Step 3. Put that into the first equation. 16 over a squared becomes 16 times 9 over 4 b squared. That's thirty six over b squared."
    },
    {
      "id": "b15",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 3,
      "formula_refs": [],
      "on_screen": "Solve for b²",
      "narration": "Add the 9 over b squared. Thirty six plus nine is forty five, so 45 over b squared equals 1. That means b squared is 45."
    },
    {
      "id": "b16",
      "kind": "step",
      "visual": "number_line",
      "step_ref": 3,
      "formula_refs": [],
      "on_screen": "a² and b²",
      "narration": "And a squared is four ninths of 45, which is 20. So a squared is 20, and b squared is 45. b is bigger, just like the question promised."
    },
    {
      "id": "b17",
      "kind": "check",
      "visual": "equation_build",
      "step_ref": 3,
      "formula_refs": [],
      "on_screen": "Quick check",
      "narration": "Quick sanity check with the point. 16 over 20 is 4 over 5. 9 over 45 is 1 over 5. Together, exactly 1. It fits. In an exam, this check takes ten seconds, and it can save you a wrong answer."
    },
    {
      "id": "b18",
      "kind": "step",
      "visual": "ellipse",
      "step_ref": 4,
      "formula_refs": [],
      "on_screen": "The latus rectum",
      "narration": "Step 4, the latus rectum. It's the chord through the focus, cutting straight across the ellipse. Since this ellipse stands tall, the chord runs sideways."
    },
    {
      "id": "b19",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 4,
      "formula_refs": [],
      "on_screen": "Step 4: the formula",
      "narration": "For a tall ellipse, its length is 2 a squared over b. Not 2 b squared over a. See it? That swap is the trap, again."
    },
    {
      "id": "b20",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 4,
      "formula_refs": [],
      "on_screen": "Plug in",
      "narration": "Plug in. 2 times 20 is 40, over root 45. And root 45 is 3 root 5. So we have 40 over 3 root 5."
    },
    {
      "id": "b21",
      "kind": "step",
      "visual": "equation_build",
      "step_ref": 4,
      "formula_refs": [],
      "on_screen": "Simplify",
      "narration": "Multiply the top and the bottom by root 5. That's 40 root 5 over fifteen, which simplifies to 8 root 5 over 3. Option D."
    },
    {
      "id": "b22",
      "kind": "check",
      "visual": "grid_table",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "Why A is a trap",
      "narration": "And here's why option A catches so many people. Examiners put it there on purpose. 4 root 5 by 3 is exactly half of our answer. That's a squared over b. Just half the chord. Forget the 2, and boom, you pick A."
    },
    {
      "id": "b23",
      "kind": "recap",
      "visual": "equation_build",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "The whole method",
      "narration": "Let's stack it all up. The point gives equation 1. The eccentricity, with the small one on top, gives equation 2. Solve them to get 20 and 45. Then 2 a squared over b."
    },
    {
      "id": "b24",
      "kind": "recap",
      "visual": "text_card",
      "step_ref": null,
      "formula_refs": [],
      "on_screen": "Your turn",
      "narration": "Now your turn. Keep everything the same, but say a is greater than b. Which formulas flip, and what is the latus rectum now? Try it, and I'll see you in the next one."
    }
  ]
}
```

### 6.2 scene_plan.json
```json
{
  "question_id": "maths_Main2",
  "scenes": [
    {
      "id": "s01",
      "beat_ids": [
        "b01"
      ],
      "template": "text_card",
      "params": {
        "title": "The trap",
        "body": "One detail.\nOne trap."
      }
    },
    {
      "id": "s02",
      "beat_ids": [
        "b02"
      ],
      "template": "text_card",
      "params": {
        "title": "The question",
        "body": "Ellipse x²/a² + y²/b² = 1 passes through (4, 3).\nEccentricity is √5/3.\nFind the length of the latus rectum."
      }
    },
    {
      "id": "s03",
      "beat_ids": [
        "b03"
      ],
      "template": "text_card",
      "params": {
        "title": "Easy to miss",
        "body": "a < b"
      }
    },
    {
      "id": "s04",
      "beat_ids": [
        "b04",
        "b05"
      ],
      "template": "answer_reveal",
      "params": {
        "title": "The options",
        "options": [],
        "correct": "D"
      }
    },
    {
      "id": "s05",
      "beat_ids": [
        "b06"
      ],
      "template": "equation_build",
      "params": {
        "title": "The usual mistake",
        "lines": [
          "e^2=1-\\frac{b^2}{a^2}",
          "\\text{(only true when } a>b\\text{)}"
        ]
      }
    },
    {
      "id": "s06",
      "beat_ids": [
        "b07"
      ],
      "template": "equation_build",
      "params": {
        "title": "Try it here",
        "lines": [
          "a<b \\Rightarrow \\frac{b^2}{a^2}>1",
          "e^2=1-\\frac{b^2}{a^2}<0",
          "\\text{impossible!}"
        ]
      }
    },
    {
      "id": "s07",
      "beat_ids": [
        "b08"
      ],
      "template": "ellipse",
      "params": {
        "title": "A tall ellipse",
        "a2": 20,
        "b2": 45
      }
    },
    {
      "id": "s08",
      "beat_ids": [
        "b09"
      ],
      "template": "equation_build",
      "params": {
        "title": "Step 1: use the point",
        "lines": [
          "x=4,\\ y=3",
          "\\frac{4^2}{a^2}+\\frac{3^2}{b^2}=1"
        ]
      }
    },
    {
      "id": "s09",
      "beat_ids": [
        "b10"
      ],
      "template": "equation_build",
      "params": {
        "title": "Equation (1)",
        "lines": [
          "\\frac{16}{a^2}+\\frac{9}{b^2}=1 \\qquad (1)"
        ]
      }
    },
    {
      "id": "s10",
      "beat_ids": [
        "b11"
      ],
      "template": "equation_build",
      "params": {
        "title": "Step 2: eccentricity",
        "lines": [
          "\\text{tall ellipse: } e^2=1-\\frac{a^2}{b^2}"
        ]
      }
    },
    {
      "id": "s11",
      "beat_ids": [
        "b12"
      ],
      "template": "equation_build",
      "params": {
        "title": "Equation (2)",
        "lines": [
          "e^2=\\frac{5}{9}",
          "\\frac{a^2}{b^2}=\\frac{9}{9}-\\frac{5}{9}",
          "\\frac{a^2}{b^2}=\\frac{4}{9} \\qquad (2)"
        ]
      }
    },
    {
      "id": "s12",
      "beat_ids": [
        "b13"
      ],
      "template": "text_card",
      "params": {
        "title": "Notice",
        "body": "a² = (4/9) b²"
      }
    },
    {
      "id": "s13",
      "beat_ids": [
        "b14"
      ],
      "template": "equation_build",
      "params": {
        "title": "Step 3: combine them",
        "lines": [
          "\\frac{16}{a^2}=\\frac{16\\cdot 9}{4b^2}=\\frac{36}{b^2}"
        ]
      }
    },
    {
      "id": "s14",
      "beat_ids": [
        "b15"
      ],
      "template": "equation_build",
      "params": {
        "title": "Solve for b²",
        "lines": [
          "\\frac{36}{b^2}+\\frac{9}{b^2}=\\frac{45}{b^2}=1",
          "b^2=45"
        ]
      }
    },
    {
      "id": "s15",
      "beat_ids": [
        "b16"
      ],
      "template": "number_line",
      "params": {
        "title": "a² and b²",
        "x_range": [
          0,
          50
        ],
        "marks": [
          {
            "value": 20,
            "label": "a² = 20"
          },
          {
            "value": 45,
            "label": "b² = 45"
          }
        ]
      }
    },
    {
      "id": "s16",
      "beat_ids": [
        "b17"
      ],
      "template": "equation_build",
      "params": {
        "title": "Quick check",
        "lines": [
          "\\frac{16}{20}+\\frac{9}{45}=\\frac{4}{5}+\\frac{1}{5}=1"
        ]
      }
    },
    {
      "id": "s17",
      "beat_ids": [
        "b18"
      ],
      "template": "ellipse",
      "params": {
        "title": "The latus rectum",
        "a2": 20,
        "b2": 45,
        "show_foci": true,
        "show_latus_rectum": true
      }
    },
    {
      "id": "s18",
      "beat_ids": [
        "b19"
      ],
      "template": "equation_build",
      "params": {
        "title": "Step 4: the formula",
        "lines": [
          "\\text{tall ellipse: } L=\\frac{2a^2}{b}",
          "\\text{not } \\frac{2b^2}{a}"
        ]
      }
    },
    {
      "id": "s19",
      "beat_ids": [
        "b20"
      ],
      "template": "equation_build",
      "params": {
        "title": "Plug in",
        "lines": [
          "L=\\frac{2\\cdot 20}{\\sqrt{45}}=\\frac{40}{3\\sqrt{5}}"
        ]
      }
    },
    {
      "id": "s20",
      "beat_ids": [
        "b21"
      ],
      "template": "equation_build",
      "params": {
        "title": "Simplify",
        "lines": [
          "\\frac{40}{3\\sqrt{5}}\\cdot\\frac{\\sqrt{5}}{\\sqrt{5}}",
          "=\\frac{40\\sqrt{5}}{15}",
          "L=\\frac{8\\sqrt{5}}{3}"
        ]
      }
    },
    {
      "id": "s21",
      "beat_ids": [
        "b22"
      ],
      "template": "grid_table",
      "params": {
        "title": "Why A is a trap",
        "header": [
          "Formula",
          "Value",
          "Option"
        ],
        "rows": [
          [
            "a²/b (half chord)",
            "4√5/3",
            "A"
          ],
          [
            "2a²/b (full chord)",
            "8√5/3",
            "D, correct"
          ],
          [
            "2b²/a (wrong axis)",
            "9√5",
            "none"
          ]
        ]
      }
    },
    {
      "id": "s22",
      "beat_ids": [
        "b23"
      ],
      "template": "equation_build",
      "params": {
        "title": "The whole method",
        "lines": [
          "\\frac{16}{a^2}+\\frac{9}{b^2}=1",
          "\\frac{a^2}{b^2}=\\frac{4}{9}",
          "a^2=20,\\ b^2=45",
          "L=\\frac{2a^2}{b}=\\frac{8\\sqrt{5}}{3}"
        ]
      }
    },
    {
      "id": "s23",
      "beat_ids": [
        "b24"
      ],
      "template": "text_card",
      "params": {
        "title": "Your turn",
        "body": "What if a > b?\nL = ?"
      }
    }
  ]
}
```

## 7. What we are asking for

Please rewrite the four prompts in section 5 so that:
1. Haiku 5.5 passes G1 and G2 on the first try as often as possible (each repair costs a call).
2. The video follows the shape in the script prompt (hook, question, options, early answer, common
   mistake, explained steps, wrong option, recap, challenge) and sounds like a tutor, like the example.
3. Every placeholder stays, and the output JSON shapes stay exactly as in section 3.
4. The numbers rule (G1 rule 7) is handled on purpose.
5. The prompts stay short enough to be cheap; move anything that is the same for every question to
   the top, so it can be cached.

Also tell us which gate checks you think are wrong or too strict, and why.
