---
name: swiggy-zomato-comparison
description: Compare Swiggy and Zomato Google Play reviews for any period, to find where Swiggy does well and Zomato does badly. Separate agents collect, count, recount, analyse, challenge, write and check, and the result is a private local draft for approval. Use whenever the user asks to compare Swiggy and Zomato reviews, wants a competitor review comparison, or names a period for one, such as "/swiggy-zomato-comparison November 2026" or "compare us with Swiggy for the last 7 days".
---

# Swiggy and Zomato comparison

`scripts/workflow.js` holds the whole process: every stage, every agent's instructions and every check. Your part is to agree the dates, start the agents it asks for and report the result. Starting this skill is the user's request for separate agents.

Don't do an agent's work yourself, skip a stage, or change its instructions. The value of the result is that separate agents checked it.

## 1. Agree the dates

If the user gave no period, ask with AskUserQuestion: "Which period should the comparison cover?" Offer the last complete month (name it), the last 3 complete months, and the last 7 days (give the dates, ending yesterday).

Turn the answer into exact dates:

```bash
.venv/Scripts/python -B .claude/scripts/compare_reviews.py period --last-days 7
```

Or use `--last-months 3`, or `--start 2026-11-01 --end 2026-11-30`. If the period could mean two ranges, ask.

If `data/compare/<period>/draft.html` already exists, a new run overwrites it, even if the user approved it. Ask first. If the folder exists without a draft, another session may be working on it: say so and ask before continuing.

Tell the user the dates, and that a run uses at least 12 agents and a noticeable share of their plan.

## 2. Run it

**If you have the `Workflow` tool,** call it with `scriptPath` set to the full path of `scripts/workflow.js` and `args` set to the exact dates, such as `01/11/2026 to 30/11/2026`. Then go to step 3.

**Otherwise,** use the runner, which follows the same file:

```bash
node .claude/skills/swiggy-zomato-comparison/scripts/run.mjs start "01/11/2026 to 30/11/2026"
```

It prints a `run` number and a `start_together` list. Then repeat:

1. Start one new `general-purpose` agent for each item, all in the same message. Give each only this: "Your full task is in `<task>`, in the project folder `<full path>`. Read it and carry it out exactly." Don't add your views or other agents' results.
2. Wait until all of them have finished. While you wait, tell the user in a line which stage is running.
3. Run `run.mjs next <run>`. It prints the next agents, or `done: true`.

If an item has a `problem`, its saved answer was missing something. Send that problem to the same agent and ask it to correct its file. If an agent fails, start a new one for the same task once. If that fails too, run `run.mjs skip <run> <label>`: the workflow then stops safely. Never write or edit an answer file yourself.

A run can be continued later with `next <run>`, even from another session.

## 3. Report the result

- **`result` with "Draft ready":** give the link to the draft, the main findings in two or three lines, which app does better overall, how many figures the recount matched, what was dropped, and any warnings.
- **"NOT READY":** say so first, and list the open problems.
- **`stopped`:** give the reason in plain words. There is no checked draft, so don't present one.

The draft stays on the user's computer. Don't publish, share, commit or move it into `report/` unless they ask: this repository is public.
