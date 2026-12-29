"use strict";
// English annotations for docs/traces.json. Every branch is available offline, including failures.
const studies = [
  {
    id: "path", name: "Graph traversal", label: "Agent trace  /  T007", cost: "8 graph reads  ·  2 model calls",
    title: "What connects a painting and a dish?",
    summary: "The agent rules out a direct link, then verifies the route through a low table two ways.",
    question: "连通 1915.110 和 1989.306 的共展最短路径是什么？最多四跳。还请判断是否同类。",
    log: "bridge(n1, n2)  +  same(n1, n2)\n3 initial tasks  →  4 final tasks\nidentity · exhibit · kind · pair · via · identity · exhibit · neighbors",
    steps: [
      ["Probe", "No shared show", "The first lookup returns no rows",
       "The visitor asks for a path of at most four edges and a category comparison. The scheduler starts with a direct exhibition check. The two works have no shared exhibition, so the two-edge route is ruled out.",
       "probe:n1,n2", "empty · 0", "An empty result completes the probe. The dependent path goal can now decide how to continue.", "curator/graph.py", "search"],
      ["Compare", "Different types", "The independent goal can finish",
       "The category comparison has no dependency on the exhibition search. Both tasks were ready in the same batch. The catalogue classifies the first work as Painting and the last as Ceramic.",
       "goal:1", "done · 1", "Batch preparation groups compatible reads. The scheduler executes the ready tools in order.", "orchestration/policy.py", "search"],
      ["Extend", "One new task", "The plan changes after a graph read",
       "A direct path failed, but the depth limit allows one intermediary. The controller adds a path lookup and makes the unfinished goal depend on it. The category result stays complete.",
       "goal:0", "extend · 0", "This is ordinary path expansion. It leaves the single repair opportunity available for a missing request.", "gallery/kernel.py", "extend"],
      ["Verify", "Two checks agree", "Two traversals find the same five nodes",
       "A four-edge Cypher query returns a witness. A second operation intersects the two exhibition neighbourhoods. Both find the same table and the same two exhibition IDs. Each link also appears in the raw records.",
       "path:goal:0", "done · 5", "The two methods use the same catalogue. Their agreement checks the traversal logic. Disagreement blocks publication.", "conductor/graph.py", "verify"],
      ["Resolve", "Four-hop path", "One table completes the path",
       "The painting and the table appeared in Stories from Storage. The table and the dish appeared in The Severance and Greta Millikin Collection. The resumed goal returns this four-edge path. The two endpoint categories differ.",
       "goal:0", "done · 1", "The service checks the path and attaches catalogue sources. Select any object above to inspect its museum record.", "curator/answer.py", "complete"]
    ]
  },
  {
    id: "memory", name: "Working memory", label: "Working memory  /  T035", cost: "6 graph reads  ·  0 model calls",
    title: "Which object does “the first one” mean?",
    summary: "The current focus changes twice. The original order stays fixed across three turns.",
    question: "1960.42 与 1995.383，两条记录各自归入什么类型？\n只看第二个编号，馆里给出的断代是？\n余下的第一件请照录材质。",
    log: "1  type(n1)  +  type(n2)     identity · kind\n2  year(p2)                  identity · time\n3  medium(p1)                identity · material",
    facts: [["01  /  Both objects", "Metalwork", "1960.42 and 1995.383"], ["02  /  Second object", "mid-900s-late 1200s", "Date of 1995.383"], ["03  /  First object", "bronze", "Material of 1960.42"]],
    steps: [
      ["Bind", "Two objects", "Keep order and focus separate", "The first turn asks for two categories. Both are Metalwork. The service saves the two object handles in the visitor’s original order, even though their answers match.", "type(n1), type(n2)", "turn 1", "The next question can refer to either position. A previous answer supplies context only.", "curator/answer.py"],
      ["Focus", "Second object", "One turn narrows the focus", "The next question asks for the date of the second object. The resolver binds p2 to 1995.383 and reads its date. It keeps both original handles available.", "year(p2)", "turn 2", "Only the requested field is read after checking the object identity.", "gallery/memory.py"],
      ["Return", "First object", "A fresh read answers the follow-up", "The final turn returns to the first work. The resolver chooses 1960.42 and reads its material from the catalogue. The fixed controller used two model requests in this dialogue. The agent used none.", "medium(p1)", "turn 3", "All three turns still check their fields against the graph. Both controllers passed this dialogue.", "gallery/memory.py"]
    ]
  },
  {
    id: "branch", name: "Conditional plans", label: "Conditional planning  /  T053", cost: "5 graph reads  ·  3 model calls",
    title: "What if only one record has an exhibition?",
    summary: "The visitor wants exhibition IDs for each work, with material as a fallback for each missing list.",
    question: "对一下两项的断代记录，第一项 1930.311、第二项 1982.54。\n各自有没有展览编号？逐件给，有空缺的用那件的材料补上。",
    log: "year(n1)  +  year(n2)\nshows|medium(p1)  +  shows|medium(p2)\nprobe:p1 → empty     probe:p2 → done\ngoal:0 → medium      goal:1 → shows",
    facts: [["1930.311  /  No formal ID", "glazed stoneware", "Fallback field · material"], ["1982.54  /  One formal ID", "309644", "Requested field · exhibition"]],
    steps: [
      ["Review", "Invalid proposal", "Fix the proposal before execution", "The first turn establishes two dates. On the follow-up, the first proposal fails validation because it pairs the wrong fallback operations. A single review yields one valid conditional goal for each object.", "parse → reflect", "accepted", "Plan review happens before any goal runs. Post-execution repair has a separate limit.", "curator/plan.py"],
      ["Probe", "Two results", "Check the condition separately", "The first exhibition list is empty. The second contains 309644. Both probes complete, so each dependent goal can choose its own field.", "probe:p1 · probe:p2", "0 and 1", "The service checks actual rows before choosing which material fields to read.", "curator/graph.py"],
      ["Select", "One fallback", "The answer uses one field per work", "The first record contributes its material. The second contributes its exhibition ID. An empty list here means that no formal ID appears in this snapshot. It says nothing about undocumented exhibitions.", "goal:0 · goal:1", "done", "The conditional branch is selected locally. It needs no additional model request.", "curator/graph.py"]
    ]
  },
  {
    id: "comparison", name: "Controller comparison", label: "Controlled comparison  /  N055", cost: "Same reader  ·  Same three records",
    title: "Why did both systems get the same score?",
    summary: "Only one controller checked the condition in the graph. Both final answers were correct.",
    question: "查 1915.388 与 1947.579 的所有共同展号，若没有共同展号，则按顺序给出两件的作品类别原词。",
    log: "D    clarify  ·  0 reads  ·  no graph witnesses\nE    answered ·  4 reads  ·  both records checked\nE    joint|same(n1,n2) → empty → same\nD/E  1915.333, 1915.388, 1947.579 → identical reader input",
    facts: [["Fixed  /  0 reads", "Clarification", "Hybrid retrieval fills all three slots"], ["Agent  /  4 reads", "Condition verified", "Both objects supply graph evidence"], ["Shared reader", "Same answer", "Ceramic and Miscellaneous"]],
    steps: [
      ["Validate", "Incomplete plan", "The proposal fails validation", "The visitor asks for all shared exhibition IDs. If there are none, the answer should contain the two types. Both controllers receive the same proposal and review. The fixed controller asks for clarification.", "fixed · plan", "clarify", "The controlled study still supplies retrieved text to its common reader when a controller cannot select sources.", "curator/plan.py"],
      ["Recover", "Check the branch", "The agent reconstructs a complete condition", "The local validator can account for both objects and the fallback operation. The shared exhibition query returns no rows. The agent then reads both categories. It has now checked four graph operations.", "joint|same(n1,n2)", "answered", "Recovery runs before execution. The agent must cover every bound object and validate the entire fallback.", "gallery/intent.py"],
      ["Compare", "Identical inputs", "The reader sees the same evidence", "Hybrid retrieval already found both requested records. After filling the remaining slots and sorting by accession number, the two readers receive byte-identical input. The final score cannot distinguish these execution paths.", "D and E · same input", "both pass", "Across the six conditional questions, recovery cost 21 extra graph reads. This is a control-flow difference, with no gain in final-reader accuracy.", "../experiments/compare.py"]
    ]
  },
  {
    id: "repair", name: "Controlled repair", label: "Fault injection  /  Controlled check", cost: "1 task reused  ·  1 task added",
    title: "Can the agent recover a missing field?",
    summary: "A deliberately incomplete plan requests only the date. The question also asks for the object type.",
    question: "1954.583 · 年代与类别。受控测试在初始计划中故意省略类别。",
    log: "initial    year(n1)\nreview     missing type(n1)\nrevised    year(n1)  +  type(n1)\n1 completed task reused  ·  1 new task",
    facts: [["01  /  Completed", "1707", "Date of 1954.583"], ["02  /  Review", "Missing type", "An explicit requirement remains"], ["03  /  Added", "Painting", "Only the missing field is read"]],
    steps: [
      ["Omit", "Injected fault", "Start with an incomplete plan", "The test intentionally removes the type operation. The date lookup still completes and returns 1707. This creates a known error in the proposed plan.", "year(n1)", "done", "This controlled test is outside the scored dialogue set. The Python demo includes a separate omission on the path task.", "gallery/intent.py"],
      ["Review", "One gap", "Compare the completed work with the request", "An independent pass recorded the explicit fields before planning. Comparing that list with the completed goals reveals a missing type lookup.", "inspect", "amend", "The review can identify a gap only when the request parser represented it. Ambiguity can still escape the check.", "gallery/intent.py"],
      ["Append", "One new task", "Preserve the verified date", "The service validates the additional type operation, reuses the completed date and returns Painting. All 18 controlled variants kept the original fact and recovered the omitted one.", "amend → type(n1)", "done", "No post-execution repair occurred naturally in the 86-turn test. The experiment checks behavior under a known fault.", "gallery/kernel.py"]
    ]
  },
  {
    id: "scope", name: "Failure analysis", label: "Failed dialogue  /  T018", cost: "2 graph reads  ·  2 model calls",
    title: "How can a correct count fail?",
    summary: "The visitor asks whether a count of two is reliable. The agent adds an unrequested result.",
    question: "1956.717 的展览场数写了 2，按展号计是否可靠？",
    log: "plan       count(n1)  +  shows(n1)\nreads      identity · exhibit\nrequired   1 fact     published   2 facts\nverified   2 facts    outcome     failed",
    facts: [["01  /  Claim", "2 exhibitions", "The visitor’s proposed count"], ["02  /  Verified", "1 exhibition", "Formal ID 442466"], ["03  /  Extra output", "442466", "Repeated as a separate conclusion"]],
    steps: [
      ["Plan", "Two goals", "The error starts in the plan", "The question asks whether 1956.717 has two exhibitions. The planner schedules both a count check and an explicit list of exhibition IDs.", "count(n1) · shows(n1)", "extra goal", "A supporting identifier is useful evidence. Giving it its own conclusion changes the requested scope.", "curator/plan.py"],
      ["Read", "One exhibition", "The graph returns a valid result", "The catalogue has one formal exhibition ID. Deduplication returns one, correctly contradicting the visitor’s claim. The second goal reuses that verified exhibition record.", "identity → exhibit", "verified", "Two output facts link back to a source. That alone cannot establish that both were requested.", "conductor/graph.py"],
      ["Grade", "Scope failed", "A sourced answer can still over-answer", "The separate exhibition listing exceeds the reference scope. Both controllers fail the strict dialogue. The failure remains visible in the published results.", "requested 1 · emitted 2", "failed", "The strict evaluator measures coverage and extra claims alongside provenance. The five-way reader test uses a different rubric.", "../benchmarks/scoring.py"]
    ]
  }
];

const find = id => document.getElementById(id);
const number = n => String(n).padStart(2, "0");
const make = (tag, value) => {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  return node;
};
let current;
let position;
const tabs = studies.map(item => {
  const button = make("button", item.name);
  button.type = "button";
  button.addEventListener("click", () => selectCase(item));
  find("cases").append(button);
  return button;
});

function step(index, moveFocus = false) {
  const items = current.steps;
  position = Math.max(0, Math.min(items.length - 1, index));
  const [name, note, title, text, task, outcome, constraint, file, phase] = items[position];
  const active = position === items.length - 1;
  const controls = find("rail").children;
  for (const [n, button] of Array.from(controls).entries()) {
    if (n === position) button.setAttribute("aria-current", "step");
    else button.removeAttribute("aria-current");
  }
  for (const [i, fact] of Array.from(find("facts").children).entries()) {
    fact.classList.toggle("active", current.id === "branch" ? position > 0 : position === i);
  }
  find("hero").dataset.progress = phase || "complete";
  find("title").textContent = title;
  find("explanation").textContent = text;
  find("tool").textContent = task;
  find("outcome").textContent = outcome;
  find("invariant").textContent = constraint;
  find("source").href = "../core/" + file;
  find("meter").textContent = "Step " + number(position + 1) + " of " + number(items.length);
  find("back").disabled = position === 0;
  find("next").textContent = active ? "Replay" : "Next step";
  if (moveFocus) controls[position].focus({preventScroll: true});
}

function selectCase(item) {
  choose(item);
  if (location.hash.slice(1) !== item.id) location.hash = item.id;
}

function choose(item) {
  current = item;
  tabs.forEach((button, index) => button.setAttribute("aria-current", String(item === studies[index])));
  find("label").textContent = item.label;
  find("cost").textContent = item.cost;
  find("heading").textContent = item.title;
  find("lede").textContent = item.summary;
  find("chain").style.display = item.facts ? "none" : "";
  find("facts").className = item.facts ? "facts" : "";
  find("facts").style.setProperty("--columns", (item.facts || []).length);
  find("facts").replaceChildren(...(item.facts || []).map(([head, main, sub]) => {
    const fact = make("div");
    fact.className = "fact";
    fact.append(make("b", head), make("strong", main), make("small", sub));
    return fact;
  }));
  find("record").open = false;
  find("request").style.whiteSpace = "pre-line";
  find("request").textContent = item.question;
  find("log").textContent = item.log;
  find("proof").href = item.id === "repair" ? "repair.json" : "traces.json";
  find("proof").textContent = item.id === "repair" ? "Injection log" : "Recorded trace";
  if (item.id === "comparison") {
    find("proof").href = "../experiments/test-predictions.json";
    find("proof").textContent = "Paired predictions";
  }
  find("rail").replaceChildren(...item.steps.map(([name, note], n) => {
    const button = make("button");
    button.type = "button";
    button.setAttribute("aria-label", "Step " + (n + 1) + ", " + name + ", " + note);
    const head = make("strong");
    head.append(make("b", number(n + 1)), name);
    button.append(head, make("small", note));
    button.addEventListener("click", () => step(n));
    return button;
  }));
  step(item.steps.length - 1);
}
find("next").addEventListener("click", () => step((position + 1) % current.steps.length));
find("back").addEventListener("click", () => step(position - 1));
document.addEventListener("keydown", e => {
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
  e.preventDefault();
  const change = e.key === "ArrowRight" ? 1 : -1;
  if (find("cases").contains(e.target)) {
    const focused = tabs.indexOf(e.target.closest("button"));
    const next = (focused + change + tabs.length) % tabs.length;
    selectCase(studies[next]);
    tabs[next].focus();
  } else {
    step((position + change + current.steps.length) % current.steps.length, find("rail").contains(e.target));
  }
});
choose(studies.find(item => item.id === location.hash.slice(1)) || studies[0]);
window.addEventListener("hashchange", () => {
  const item = studies.find(candidate => candidate.id === location.hash.slice(1)) || studies[0];
  if (item !== current) choose(item);
});
