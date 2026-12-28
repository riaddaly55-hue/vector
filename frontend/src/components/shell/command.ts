/**
 * Local navigation commands typed in the command bar ("Vector, open Research", «فيكتور، افتح البحث»). They
 * are recognised in the browser, need no model and no network, and only ever open or close views: a command
 * can never start a tool, approve anything or switch on a microphone or camera. Anything else goes to the
 * conversation (when the profile offers it). Spoken commands are understood by the voice session
 * (backend voice/commands.py), which knows the same names and many more forms.
 */
import type { MessageKey } from "../../i18n/messages";
import type { ScreenId } from "../screens/types";
import { isView, type ViewName } from "../../workspaces/store";
import commands from "../../../../backend/src/vector/config/commands.json";

export type NavCommand =
  /** a page of the dashboard */
  | { kind: "open"; screen: ScreenId; label: MessageKey }
  /** a workspace of its own (opening one never starts a camera, a microphone or a tool) */
  | { kind: ViewName }
  | { kind: "dashboard" }
  | { kind: "close" }
  | { kind: "home" };

interface Target { names: string[]; screen?: string; view?: string; label?: string }
// one list of names for typed and spoken commands (the voice grammar reads the same file)
const TARGETS = commands.targets as Target[];

// longer phrases first: "show me" must not stop at "show"
const OPEN = /^(?:show me|open up|open|show|go to|switch to|launch|bring up|افتح|اعرض|اذهب إلى|اذهب الى|انتقل إلى|انتقل الى)\s+/u;
const CLOSE = /^(?:close|close it|close this|close window|dismiss|أغلق|اغلق|أغلقها|اغلقها|أغلق النافذة)$/u;
const HOME = /^(?:go home|go back home|back home|return home|home|sleep|ارجع للرئيسية|ارجع إلى الرئيسية|ارجع الى الرئيسية|عد إلى الرئيسية|عد الى الرئيسية|الرئيسية)$/u;
const WAKE = /^(?:(?:hey|ok|okay)\s+)?(?:vector|v\.e\.c\.t\.o\.r\.?|فيكتور)\s*[,،:]?\s*/u;
const FILLER = /^(?:the|my|ال)\s+/u;
const SUFFIX = /\s+(?:workspace|screen|window|panel|page|tab|please)$/u;

/** The title of a workspace, for "Opening …". */
export function viewLabel(view: ViewName): MessageKey | null {
  return (TARGETS.find((x) => x.view === view)?.label as MessageKey | undefined) ?? null;
}

/** The navigation command in `text`, or null when it is not one (then it is a message for the conversation). */
export function parseCommand(text: string): NavCommand | null {
  let s = text.trim().toLowerCase().replace(/[.!؟?]+$/u, "").replace(/\s+/gu, " ");
  s = s.replace(WAKE, "");
  if (CLOSE.test(s)) return { kind: "close" };
  if (HOME.test(s)) return { kind: "home" };
  const m = OPEN.exec(s);
  if (!m) return null;
  let rest = s.slice(m[0].length).replace(FILLER, "");
  while (SUFFIX.test(rest)) rest = rest.replace(SUFFIX, "");
  for (const { names, screen, view, label } of TARGETS) {
    if (!names.includes(rest)) continue;
    if (screen) return { kind: "open", screen: screen as ScreenId, label: label as MessageKey };
    if (isView(view) || view === "dashboard" || view === "home") return { kind: view };
  }
  return null;
}
