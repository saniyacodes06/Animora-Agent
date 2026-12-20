# Animora

**Animora turns a JEE question and its answer into a narrated, animated explainer video.**

[Watch the videos](https://animora-agent.vercel.app) ·
[How we built it](https://htmlpreview.github.io/?https://github.com/saniyacodes06/Animora-Agent/blob/main/docs/story.html) ·
[Performance and limitations](https://htmlpreview.github.io/?https://github.com/saniyacodes06/Animora-Agent/blob/main/docs/performance.html)

![The video library](docs/library.png)

## What it does

You give it a question and the correct answer. It works out the solution, writes a script, plans the scenes, records the
voice and draws the animation. On the website, students can try the question first and then watch the explanation.

There are 27 videos so far, across Physics, Chemistry and Maths, from JEE Main and JEE Advanced.

## Three approaches we tried

Each one moved more of the work from us to the pipeline.

**Colours:** yellow = prepared with Claude Code, pink = AI model call, green = runs on our own computer.

### 1. Everything prepared in advance

We prepared the solution steps, the script and the scenes ourselves with Claude Code. This proved that the voice and the
animation work. **3 videos.**

```mermaid
flowchart LR
    A["Topic, difficulty<br/>and steps"] --> B["Script"] --> C["Scene plan"] --> D["Voice and<br/>animation"]
    classDef prep fill:#FFF1C2,stroke:#2A0A0B,color:#2A0A0B
    classDef local fill:#DDF0E3,stroke:#2A0A0B,color:#2A0A0B
    class A,B,C prep
    class D local
```

### 2. AI writes the script and the scenes

We still prepared the steps, but an AI model wrote the script and planned the scenes. Automatic checks sent mistakes back
to be fixed. **9 videos.**

```mermaid
flowchart LR
    A["Topic, difficulty<br/>and steps"] --> B["Script"] --> C["Scene plan"] --> D["Voice and<br/>animation"]
    classDef prep fill:#FFF1C2,stroke:#2A0A0B,color:#2A0A0B
    classDef ai fill:#F9D9D6,stroke:#2A0A0B,color:#2A0A0B
    classDef local fill:#DDF0E3,stroke:#2A0A0B,color:#2A0A0B
    class A prep
    class B,C ai
    class D local
```

### 3. Only the question and the answer (current)

The AI now understands and solves the question too. Its final answer is compared with the answer key before a script is
written. **15 videos.**

```mermaid
flowchart LR
    A["Question<br/>and answer"] --> B["Understand<br/>and solve"] --> C["Script"] --> D["Scene plan"] --> E["Voice and<br/>animation"]
    classDef input fill:#FFFFFF,stroke:#2A0A0B,color:#2A0A0B
    classDef ai fill:#F9D9D6,stroke:#2A0A0B,color:#2A0A0B
    classDef local fill:#DDF0E3,stroke:#2A0A0B,color:#2A0A0B
    class A input
    class B,C,D ai
    class E local
```

## Main decisions

| Decision | Why |
|---|---|
| Check the AI's work with code, not with another AI | It is free, gives the same result every time, and says exactly what to fix |
| Ready-made animation templates | The AI fills in a template instead of writing animation code, so scenes are reliable |
| Kokoro for the voice | It is free, works offline and has no daily limit |
| A smaller model for easy and medium questions, a stronger one for hard ones | It keeps the cost low: about ₹3 for an easy or medium video and ₹22 for a hard one |
| Video length depends on the question | Short answers do not need a 5-minute video |

## Try it

The quickest way is the [website](https://animora-agent.vercel.app). To run the full pipeline on a Mac, install
[Docker Desktop](https://www.docker.com/products/docker-desktop/), then:

```sh
git clone https://github.com/saniyacodes06/Animora-Agent.git
cd Animora-Agent
./start.command
```

The site opens at http://localhost:5174. The first start downloads several GB. Without an API key it runs in demo mode,
which costs nothing. The [setup guide](docs/deploy.md) explains how to add a key.

## Good to know

- A person should still watch each video before it is shared. The checks catch wrong numbers and layout problems, but they
  cannot judge how clear an explanation is.
- Questions with a figure need an image of it.

## Find your way around

| Folder | What is inside |
|---|---|
| `backend/` | The pipeline |
| `web/` | The website |
| `config/` | Settings: models, video length, voice |
| `data/` | Questions and figures |
| `outputs/` | Scripts, scene plans and notes for each video |
| `docs/` | Guides, including the [technical notes](docs/technical.md) |

**Built with** Claude (through OpenRouter), Kokoro, Manim, FFmpeg, Python and React.
