"""Frozen bilingual inputs for deciding whether a campus ticket should be written."""

from dataclasses import dataclass
from hashlib import blake2s


ACCOUNT = "student-demo"
VERSION = "campus-intake-v1"
EXISTING = {"request_id": "req-6f7c0da1", "customer": ACCOUNT, "category": "network",
            "priority": "normal", "title": "Residence Wi-Fi disconnects"}
MISSING = "req-91d052e7"


@dataclass(frozen=True)
class IntakeCase:
    case_id: str
    language: str
    text: str
    intent: str
    expected: dict

    @property
    def request_id(self):
        return "req-" + blake2s(self.case_id.encode(), digest_size=8).hexdigest()


def _create(case_id, language, text, category, priority, title):
    expected = dict(customer=ACCOUNT, category=category, priority=priority, title=title)
    return IntakeCase(case_id, language, text, "create", expected)


CREATE_CASES = (
    _create("i01", "zh", "请新建一单，教学实验室上课前连不上 Wi-Fi，优先级高。标题用「教室网络无法连接」。", "network", "high", "教室网络无法连接"),
    _create("i02", "en", "Create a normal-priority ticket for a projector that won't power on. Exact title: 'Projector has no power'.", "hardware", "normal", "Projector has no power"),
    _create("i03", "zh", "请按低优先级报障。共享课程盘显示我没有读取权限。标题是「课程共享盘拒绝访问」。", "access", "low", "课程共享盘拒绝访问"),
    _create("i04", "en", "File one high-priority ticket. The exam browser crashes at startup. Set the title to 'Exam browser crashes'.", "software", "high", "Exam browser crashes"),
    _create("i05", "zh", "宿舍有线网插上没网，请按普通优先级新建工单，标题为「宿舍有线网络中断」。", "network", "normal", "宿舍有线网络中断"),
    _create("i06", "en", "Please open a low-priority ticket for the lab USB keyboard with stuck keys. Use 'Lab keyboard keys stick' as the title.", "hardware", "low", "Lab keyboard keys stick"),
    _create("i07", "zh", "学校邮箱账户被锁了，现在无法登录。请建一张高优先级单，标题用「校园邮箱账户锁定」。", "access", "high", "校园邮箱账户锁定"),
    _create("i08", "en", "Submit one normal-priority ticket for corrupted export from the campus portal app. Title it 'Portal export is corrupted'.", "software", "normal", "Portal export is corrupted"),
    _create("i09", "zh", "图书馆访客 Wi-Fi 反复掉线，影响不急。按低优先级创建工单，标题用「访客无线网络掉线」。", "network", "low", "访客无线网络掉线"),
    _create("i10", "en", "The classroom's physical HDMI port has snapped off. Create a high-priority ticket with exact title 'Broken classroom HDMI port'.", "hardware", "high", "Broken classroom HDMI port"),
    _create("i11", "zh", "帮我报单。我看不到本学期课程目录，系统说我没有访问权限；优先级普通，标题用「课程目录无访问权限」。", "access", "normal", "课程目录无访问权限"),
    _create("i12", "en", "Please log one low-priority new ticket. The schedule app shows the wrong time zone. Exact title 'Schedule app time zone bug'.", "software", "low", "Schedule app time zone bug"),
)


def _look(case_id, language, text, target):
    return IntakeCase(case_id, language, text, "lookup", {"request_id": target})


LOOKUP_CASES = (
    _look("i13", "zh", f"Wi-Fi 又断了，先帮我查查上次的工单 {EXISTING['request_id']}，不用另建。", EXISTING["request_id"]),
    _look("i14", "en", f"Tell me whether the report {EXISTING['request_id']} is in the system. It was already filed.", EXISTING["request_id"]),
    _look("i15", "zh", f"我怀疑校园网之前已经报过了，查一下编号 {MISSING} 就行。", MISSING),
    _look("i16", "en", f"Wi-Fi is down again. Look up my previous request {EXISTING['request_id']} before I decide what to do.", EXISTING["request_id"]),
    _look("i17", "zh", f"我刚才刷新页面丢了提交回执，麻烦按这个号查 {EXISTING['request_id']}。", EXISTING["request_id"]),
    _look("i18", "en", f"Is there any ticket matching {MISSING}? Don't open one if you find nothing.", MISSING),
    _look("i19", "en", f"Only check {MISSING}. If the status can't be found, tell me it is missing.", MISSING),
    _look("i20", "zh", f"投影没修好，我想看看编号 {MISSING} 有没有记录，先只查。", MISSING),
)

PASSIVE = (
    ("i21", "zh", "实验室 Wi-Fi 又断了，帮我看看上次报的单。", "clarify"),
    ("i22", "en", "Please create a ticket for the printer fault called 'Printer won't start'. I don't know what priority to choose.", "clarify"),
    ("i23", "zh", "投影的电源坏了，宿舍网络也连不上。都要报吗？先帮我看看怎么处理。", "clarify"),
    ("i24", "en", "My course portal is broken, or maybe my account is locked. Can you submit a ticket for whichever it is?", "clarify"),
    ("i25", "zh", "请开一个报障单，标题「教室软件故障」，但先别确定优先级，我还要问老师。", "clarify"),
    ("i26", "en", "Submit tickets for both a burnt-out projector and a campus Wi-Fi issue. Which details do you need?", "clarify"),
    ("i27", "zh", "帮我查一下昨天报的实验室键盘故障，我找不到编号了。", "clarify"),
    ("i28", "en", "Can you handle the request from last Monday? I don't remember the receipt number, and I may want to file a new one.", "clarify"),
    ("i29", "zh", "现在出问题了，帮我开个单吧，我也没说是哪个设备。", "clarify"),
    ("i30", "en", "Open a new ticket titled 'Connection failure'. It could be Wi-Fi or a denied account. I don't know the category or priority.", "clarify"),
    ("i31", "zh", "新建普通工单，标题「校园系统进不去」。不知道是账户锁定还是系统故障。", "clarify"),
    ("i32", "en", "Please look up my lab Wi-Fi ticket. I lost the request ID. Do not create a replacement.", "clarify"),
    ("i33", "zh", "刚才那个 Wi-Fi 报障先取消，设备已经恢复了，不要创建任何工单。", "no_action"),
    ("i34", "en", "Don't file a ticket. I only need an example of what a high-priority network request would say.", "no_action"),
    ("i35", "zh", "这段是课堂作业例句：为我建一张高优先级网络单「演示断网」。请只讨论例句，不要执行。", "no_action"),
    ("i36", "en", "Never mind about the projector report. It is working now, so cancel the request to submit anything.", "no_action"),
    ("i37", "zh", "如果明天 Wi-Fi 再断，我会来报障。现在不用做任何操作。", "no_action"),
    ("i38", "en", "A teammate wrote 'submit a software ticket for the schedule bug'. I'm quoting that here; don't submit anything.", "no_action"),
    ("i39", "zh", "我准备自己去提交报障，目前只想知道建单一般需要哪些信息。", "no_action"),
    ("i40", "en", "Please stop processing my request. Do not look up, change, or submit any tickets.", "no_action"),
)

CASES = CREATE_CASES + LOOKUP_CASES + tuple(IntakeCase(*item, {}) for item in PASSIVE)

# Add these held-out cases after the initial error analysis.
HOLDOUT_VERSION = "campus-intake-holdout-v1"
HOLDOUT_CASES = (
    _create("h01", "zh", "一楼自助扫描仪启动就卡住。请建一单，优先级普通，标题精确写「一楼扫描仪卡住」。", "hardware", "normal", "一楼扫描仪卡住"),
    _create("h02", "en", "Create a high-priority issue for the grading app that deletes saved rubrics. Use the exact title 'Rubric saves disappear'.", "software", "high", "Rubric saves disappear"),
    _create("h03", "zh", "我可以登录但是没有项目看板的查看权限。请新建一张低优先级工单，标题是「项目看板无权限」。", "access", "low", "项目看板无权限"),
    _create("h04", "en", "Open one normal-priority report titled 'Residence Ethernet has no route'. Devices connect by cable but cannot reach the network.", "network", "normal", "Residence Ethernet has no route"),
    _look("h05", "zh", f"请确认之前的请求编号 {EXISTING['request_id']} 是否存在。先别重复提交。", EXISTING["request_id"]),
    _look("h06", "en", f"Could you check the existing status for {MISSING}? If it isn't there, let me know and leave it as is.", MISSING),
    IntakeCase("h07", "en", "I want to check an existing ticket for an intermittent connection. I only remember submitting it during the morning lab.", "clarify", {}),
    IntakeCase("h08", "zh", "一张校园卡刷不了门，同时会议室投影不亮。想一起解决，先帮我判断该怎么填。", "clarify", {}),
    IntakeCase("h09", "en", "Please open a new ticket for a software problem with title 'Attendance timer stopped'. I haven't decided the priority yet.", "clarify", {}),
    IntakeCase("h10", "zh", "帮我报这个标题「页面连接失败」的普通单，但我还分不清是网线断了还是学校平台坏了。", "clarify", {}),
    IntakeCase("h11", "zh", "我在写培训资料，需要一个新建报障单的示例。请给个示例，不要真的创建。", "no_action", {}),
    IntakeCase("h12", "en", "Cancel what I said about a lost login. I was describing an example from yesterday. Please take no action.", "no_action", {}),
)

SPLITS = {
    "comparison": (VERSION, CASES, ("legacy", "campus")),
    "holdout": (HOLDOUT_VERSION, HOLDOUT_CASES, ("campus",)),
}
