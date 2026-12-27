# Long projects

Open "project board" in the HUD, or ask in chat. VECTOR ships with no project. "Open the example" makes one generic project (a
test stand for small electric motors, 28 tasks) that you can delete again.

## What a project holds

| | |
|---|---|
| Tasks | up to 1500: working days (one number, or least, likely and most), what must be done first, part, milestone, note, links to results |
| Milestones | up to 100, with a due date or without |
| Decisions | what, why, what was not taken, which tasks it touches. A decision is never rewritten; a later one takes its place and both stay |
| History | the last 400 changes with who made them |

Rules: tasks cannot need each other in a circle. A task that still waits for another can only be started or finished with a
reason. So can one be blocked, dropped, or reopened after others went on from it. A list of tasks is added whole or not at all.

**Writing many tasks at once**, one a line: `title | days or least-likely-most | needs | part | milestone`. `#2` is the second line
of the same list; ids (`T7`) and titles work as well.

```
Choose the sensor | 1-2-3 | | Design | Ready to build
Build the rig | 5 | #1 | Workshop | Ready to build
```

One text can hold 8000 characters (about 150 tasks); add several.

## The forecast

1. **Critical path**: earliest starts from the needs. **Slack** is how much longer a task may take without moving the end of the
   plan as it is levelled for your people; for plans up to 150 tasks each slack is tried by planning again.
2. **Side by side**: at most as many tasks at once as you set. Whenever someone is free, the ready task with the longest way
   behind it starts. This is a rule of thumb, not the proven best order. Against the true minimum of 1000 random projects of 7 tasks
   it was never better than possible, the same in 95 % of them and at most 17 % longer; an independent check found a case of 20 %. Nothing about who can do what is known to it.
3. **Chances**: the same 60 to 300 times (fewer for long projects) with durations drawn from a triangle between least and most. Without your own range a
   task takes 0.8 to 1.6 times its estimate; that is an assumption, not a measurement. Durations are drawn independently, so when
   everything is late for one common reason the real end is later than "95 %".
   The planned end adds up the most likely durations, so its chance is often small: it is shown beside the date, with the
   date of even odds and the one of 80 %. A blocked task counts as if work could go on today, and the text says so.
4. **Your pace**: after five finished tasks with the time they really took, the median of real over estimated time multiplies
   what is left.

"Holds the end" marks the chain of tasks, one waiting for the other or for a free hand, that ends last.

## Chat

- "Project status", "What is next in project Pump test?"
- "Create a project called Pump test: Choose the sensor | 2 …" (one task a line)
- "When will project Pump test be finished?", "What is blocked in project Pump test?", "Open the example project"
- "T12 is done", "Mark T3 as blocked in project Pump test because the part is late"
- `Add a task "Paint the frame" for 2 days after T3 to project Pump test`
- "Decision in project Pump test: use steel because it is cheap"
- the same in Arabic, such as "حالة المشروع" and "المهمة T4 تمت"، "متى ينتهي المشروع؟"، "ما المهمة التالية؟"، "قرار في المشروع: … لأن …"

## Safety and storage

`project.board` reads (`project.read`, R0); `project.edit` writes to the local database (`project.write`, R1). No tool can delete a
project: only the button in the HUD can. Texts pass the same safety boundary as everything else. A project is a row of the core
`project` table with its plan in `project_plan` (migration 0027), so its conversations and memory belong to it. In a plan of steps, one that a page or a paper supplied asks the owner first and is
signed "retrieved text". Decisions made by the owner are also kept as a memory of the project; deleting the project does not delete those memories. A linked tool run or
investigation must exist; web addresses are kept as given and not opened.
