// Interface strings. English is the default; the language button switches to Chinese and the choice is remembered.

const STR = {
  en: {
    notes: 'Notes', cues: 'Lines', stats: 'Pace', search: 'Search lines and notes  (/)',
    all: 'All', open: 'Open', doing: 'Doing', done: 'Done', checked: 'Checked',
    newNote: 'Note at', newRange: 'Note on', placeholder: 'What should change here?  Enter saves, Shift+Enter new line, Esc cancels',
    suggest: 'Replacement text for this line (optional)', save: 'Save', cancel: 'Cancel', confirm: 'Add note',
    autoNote: 'Note on seek',
    reply: 'Reply', noNotes: 'No notes yet. Click or drag on the timeline, or press N, to add one at the playhead.',
    markChecked: 'Looks good', reopen: 'Reopen', delete: 'Delete', edit: 'Edit', confirmDelete: 'Delete note',
    start: 'Start', markDone: 'Mark done',
    loop: 'Loop', speed: 'Speed', reloaded: 'Reloaded', newBuild: 'New version loaded',
    stale: 'Older build on screen: {file} was saved at {source}, the build is from {built}.', staleBuilding: 'Rebuilding…',
    answered: 'answered', noCues: 'No subtitle file. Add an .srt, .vtt or cues .json next to the media to get lines and pace.',
    pace: 'Speech rate', unitEn: 'words/s', unitZh: 'chars/s', perMin: 'per min', median: 'median', net: 'net',
    gross: 'with pauses', fast: 'fast', quick: 'quick', ok: 'normal', slow: 'slow', skip: 'not counted',
    help: 'Keys', helpBody: [
      ['Space', 'play / pause'], ['N', 'note at the playhead (or on the selection)'], ['← →', '1 s  (Shift: 5 s)'],
      ['[  ]', 'previous / next line'], ['L', 'loop the current line or the selection'], ['/', 'search'],
      ['Esc', 'close / clear selection'], ['Click or drag on the timeline', 'move the playhead and open the note bar there (Note on seek); type to write the note, while it is empty Space and ← → still play and step'],
      ['Shift + drag', 'select a range (the note bar opens on it)'], ['Enter', 'add the note  (Shift+Enter: new line)'],
    ],
    lang: '中文', paused: 'Paused: the window lost focus', error: 'Error', suggestLabel: 'suggest', from: 'from',
    filesWatched: 'The page reloads by itself when the media, subtitles or notes change on disk.',
    roundN: 'Round {n}', yourMove: 'your move', toCheck: '{n} to check',
    handBack: 'Hand back to the agent', handBackN: 'Hand back {n} to the agent', handBackAgain: 'Hand back again (+{n})',
    handedBackBtn: 'Handed back', handedBack: 'handed back {t}, waiting for the agent',
    pickedUp: 'the agent picked it up {t}', approve: 'Approve this cut', approveBlocked: '{n} still open',
    approvedAt: 'approved {t} · cut {c}', withdraw: 'Withdraw approval',
    confirmApprove: 'Approve this cut?\nThis records exactly the files the page plays now.',
    earlier: 'An earlier cut was approved; the files changed since.', agentSays: 'Agent',
    handedToast: 'Handed back', approvedToast: 'Approved', reopenedToast: 'Approval withdrawn',
    untrusted: 'This folder defines hooks or gates. They do not run until you trust it: {cmd}',
    gateRefused: 'Not approved: the gate “{g}” refused.',
    choices: 'Choices', chAll: 'All', chOpen: 'To pick', chPicked: 'Picked', chSettled: 'In the cut', chNone: 'No candidates',
    noChoices: 'Nothing to pick here.', chPreview: 'Preview', chPick: 'Pick', chPickedBtn: 'Picked ✓',
    chUnpick: 'Withdraw pick', chRecommended: "agent's pick", chSource: 'source', chNeed: 'Needs', chWhy: 'Agent',
    chNow: 'Now in the cut', chPlaceholder: 'stand-in', chWaitAgent: 'Picked {c}: the agent puts it in after you hand back.',
    chGone: 'The agent no longer offers {c}.', chPickedToast: 'Picked {c} for {s}', chUnpickedToast: 'Pick withdrawn',
    chClose: 'Close preview', chNoPreview: 'No preview for this candidate', chPickThis: 'Pick this',
    handBackItems: 'Hand back {n} to the agent', approveBlockedChoices: '{n} choice(s) to pick or not in the cut yet',
    chProblem: 'Offer file',
  },
  zh: {
    notes: '标注', cues: '台词', stats: '语速', search: '搜索台词和标注（/）',
    all: '全部', open: '待处理', doing: '处理中', done: '已处理', checked: '已确认',
    newNote: '标注于', newRange: '标注区间', placeholder: '这里要改什么？Enter 保存，Shift+Enter 换行，Esc 取消',
    suggest: '这一句改成（可选）', save: '保存', cancel: '取消', confirm: '确认标注',
    autoNote: '拖动后标注',
    reply: '回复', noNotes: '还没有标注。在时间轴上点击或拖动，或按 N，就在播放位置添加。',
    markChecked: '看过了', reopen: '重新打开', delete: '删除', edit: '编辑', confirmDelete: '删除标注',
    start: '开始处理', markDone: '标为已处理',
    loop: '循环', speed: '速度', reloaded: '已重新载入', newBuild: '已载入新版本',
    stale: '画面是旧版本：{file} 保存于 {source}，当前版本构建于 {built}。', staleBuilding: '正在重新构建…',
    answered: '已回复', noCues: '没有字幕文件。把 .srt、.vtt 或 cues .json 放在媒体旁边即可显示台词和语速。',
    pace: '语速', unitEn: '词/秒', unitZh: '字/秒', perMin: '每分钟', median: '中位数', net: '净',
    gross: '含停顿', fast: '偏快', quick: '稍快', ok: '正常', slow: '偏慢', skip: '不计',
    help: '快捷键', helpBody: [
      ['空格', '播放 / 暂停'], ['N', '在播放位置（或选区）添加标注'], ['← →', '1 秒（Shift：5 秒）'],
      ['[  ]', '上一句 / 下一句'], ['L', '循环当前句或选区'], ['/', '搜索'],
      ['Esc', '关闭 / 清除选区'], ['在时间轴上点击或拖动', '移动播放位置，并在那里打开标注栏（拖动后标注）；直接打字即写标注，标注栏为空时空格和 ← → 仍控制播放'],
      ['Shift + 拖动', '选择区间（标注栏标注这个区间）'], ['Enter', '确认标注（Shift+Enter 换行）'],
    ],
    lang: 'English', paused: '窗口失去焦点，已暂停', error: '错误', suggestLabel: '改为', from: '原文',
    filesWatched: '媒体、字幕或标注在磁盘上改变时，页面会自动重新载入。',
    roundN: '第 {n} 轮', yourMove: '轮到你', toCheck: '{n} 条待确认',
    handBack: '交回给 agent', handBackN: '本轮标完 · 交回 {n} 条', handBackAgain: '再次交回（+{n}）',
    handedBackBtn: '已交回', handedBack: '{t} 已交回，等 agent 接手',
    pickedUp: '{t} agent 已接手', approve: '通过这一版', approveBlocked: '还有 {n} 条未关闭',
    approvedAt: '{t} 已通过 · 版本 {c}', withdraw: '撤回通过',
    confirmApprove: '确认通过这一版？\n会记录页面现在播放的这些文件。',
    earlier: '之前通过的是更早的一版，文件之后变过。', agentSays: 'Agent',
    handedToast: '已交回', approvedToast: '已通过', reopenedToast: '已撤回',
    untrusted: '这个文件夹定义了 hooks 或 gates，确认信任之前不会运行：{cmd}',
    gateRefused: '未通过：gate“{g}”拒绝了。',
    choices: '候选', chAll: '全部', chOpen: '待选', chPicked: '已选·待套用', chSettled: '已用上', chNone: '无候选',
    noChoices: '这里没有要选的。', chPreview: '预览', chPick: '选这个', chPickedBtn: '已选 ✓',
    chUnpick: '撤回选择', chRecommended: 'agent 推荐', chSource: '来源', chNeed: '需要', chWhy: 'Agent',
    chNow: '现在用的', chPlaceholder: '占位', chWaitAgent: '已选 {c}：交回后由 agent 放进片子。',
    chGone: 'agent 已不再提供 {c}。', chPickedToast: '{s} 选了 {c}', chUnpickedToast: '已撤回选择',
    chClose: '关闭预览', chNoPreview: '这个候选没有预览', chPickThis: '选这个',
    handBackItems: '本轮标完 · 交回 {n} 项', approveBlockedChoices: '还有 {n} 处候选未选或未放进片子',
    chProblem: '候选文件',
  },
};

let current = 'en';
try { current = localStorage.getItem('cuecut-lang') || 'en'; } catch { /* storage blocked */ }
if (!STR[current]) current = 'en';

export const lang = () => current;
export const t = (k) => STR[current][k] ?? STR.en[k] ?? k;
export const tf = (k, vars) => String(t(k)).replace(/\{(\w+)\}/g, (_, x) => vars[x] ?? '');
export function toggleLang() {
  current = current === 'en' ? 'zh' : 'en';
  try { localStorage.setItem('cuecut-lang', current); } catch { /* storage blocked */ }
}
