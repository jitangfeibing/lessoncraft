import json
import os
import urllib.request
from collections.abc import Callable
from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel, Field, ValidationError

from teaching_knowledge import KNOWLEDGE_TOOL, KnowledgeTurn, MaterialQuery

router = APIRouter()
active_tools: dict[UUID, tuple[KnowledgeTurn | None, bool, Callable | None]] = {}
STUDENT_FIELDS = {
    "studentName": "本轮明确给出的学生姓名",
    "studentNo": "本轮明确给出的学号",
    "className": "本轮明确给出的班级",
}
SCORE_FIELDS = {
    **STUDENT_FIELDS,
    "term": "本轮明确给出的学期，保留老师的说法",
    "exam": "本轮明确给出的考试名称或类型",
    "subject": "本轮明确给出的科目",
}
RANK_FIELDS = {
    **{name: description for name, description in SCORE_FIELDS.items() if name != "subject"},
    "grade": "本轮明确给出的年级，例如六年级",
    "rankScope": "老师明确说全部、全班或所有学生时填写 all，指定一位学生时可省略",
}
TIMETABLE_FIELDS = {
    "className": STUDENT_FIELDS["className"],
    "teacherName": "查询指定教师时填写教师姓名。老师查询自己的课表时填本人",
    "term": SCORE_FIELDS["term"],
    "week": "教学周次，填写 1 到 30 的数字字符串",
    "days": "星期一到日对应 1 到 7。多个星期用英文逗号分隔，例如 1,3",
}
STUDENT_UPDATE_FIELDS = {
    **STUDENT_FIELDS,
    "newName": "要改成的姓名。旧姓名仍填 studentName",
    "newStudentNo": "要改成的学号。旧学号仍填 studentNo",
    "newGender": "明确要求改成的性别，可填男、女或未填写",
    "newStatus": "明确要求改成的学籍状态，可填在读、转出或毕业",
}
FITNESS_FIELDS = {
    **STUDENT_FIELDS,
    "term": SCORE_FIELDS["term"],
    "fitnessType": "明确指定学期体测或毕业体测时填学期或毕业",
    "graduationYear": "毕业体测所对应的四位年份",
}
REQUEST_FIELDS = {
    "requestType": "只填换课、成绩更正之一。查询全部申请时省略",
    "requestStatus": "明确指定时填待审核、已通过、已驳回或已过期",
    "requestOwner": "查询自己的填写本人。明确查询其他人的填写他人",
}
STUDENT_CREATE_FIELDS = {
    **STUDENT_FIELDS,
    "newGender": "新学生的性别，可填男、女或未填写",
    "newStatus": "明确提供的新学生学籍状态，如在读",
}
GRADE_CORRECTION_FIELDS = {
    **STUDENT_FIELDS,
    "term": SCORE_FIELDS["term"],
    "exam": SCORE_FIELDS["exam"],
    "subject": SCORE_FIELDS["subject"],
    "newScore": "更正后的分数，用数字字符串。未明确分数时省略",
    "reason": "老师亲自提供的更正理由。未给出时省略",
}
SCHEDULE_SWAP_FIELDS = {
    "className": STUDENT_FIELDS["className"],
    "term": SCORE_FIELDS["term"],
    "week": TIMETABLE_FIELDS["week"],
    "fromDay": "原课所在星期，以 1 到 7 表示",
    "fromPeriod": "原课节次，以数字表示",
    "toDay": "目标课所在星期，以 1 到 7 表示",
    "toPeriod": "目标课节次，以数字表示",
    "reason": "老师亲自提供的换课理由。未给出时省略",
}
STRUCTURED_FIELDS = {
    "query_student_scores": SCORE_FIELDS,
    "query_exam_rankings": RANK_FIELDS,
    "query_student_profile": STUDENT_FIELDS,
    "query_timetable": TIMETABLE_FIELDS,
    "prepare_student_update": STUDENT_UPDATE_FIELDS,
    "query_fitness_records": FITNESS_FIELDS,
    "list_my_requests": REQUEST_FIELDS,
    "prepare_student_create": STUDENT_CREATE_FIELDS,
    "prepare_grade_correction": GRADE_CORRECTION_FIELDS,
    "prepare_schedule_swap": SCHEDULE_SWAP_FIELDS,
}
CONTEXT_FIELDS = (*{field: description for group in STRUCTURED_FIELDS.values() for field, description in group.items()},
                  "queryTool", "pendingQuestion", "lastTeachingQuestion")
CONTINUE_PREVIOUS = {"type": "boolean", "description": "承接上轮或补充条件时为 true，新查询为 false"}


def structured_tool(name: str, description: str) -> dict:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {
                "continuePrevious": CONTINUE_PREVIOUS,
                **{field: {"type": "string", "description": detail}
                   for field, detail in STRUCTURED_FIELDS[name].items()},
            },
            "required": ["continuePrevious"],
            "additionalProperties": False,
        },
    }


TOOLS = [
    structured_tool("query_student_scores", "按学生、考试和科目查成绩，也处理查分追问和补充条件。"),
    structured_tool("query_exam_rankings", "查询一次考试的总分和名次，支持指定学生或账号权限内的全部学生。"),
    structured_tool("query_student_profile", "查一位学生的姓名、学号、班级、性别或学籍状态。"),
    structured_tool("query_timetable", "查班级或教师的课表。可按学期、教学周次和星期筛选。"),
    structured_tool("prepare_student_update", "为单个学生的姓名、学号、性别或学籍状态生成待确认的修改预览。"),
    structured_tool("query_fitness_records", "查询学生学期或毕业体测总分、缺测和测量值。"),
    structured_tool("list_my_requests", "查询本人提交的换课与成绩更正申请的审核进度。"),
    structured_tool("prepare_student_create", "按明确的新生姓名、学号和班级生成待确认的新增档案。"),
    structured_tool("prepare_grade_correction", "按学生、考试、科目、新分数和原始理由生成待确认的更正申请。"),
    structured_tool("prepare_schedule_swap", "按学期、班级、周次、原节次和目标节次生成换课申请预览。"),
    {
        "name": "legacy_school_query",
        "description": "生成学情报告或回答学生管理的操作说明。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]
GUIDE = """普通备课、知识讲解、附件问答和闲聊直接回答。提到成绩或学生的教学例句、练习和计算方法也直接回答。
老师明确要查询校内真实学生、成绩、课表、学情报告或修改档案时，直接调用相应教务工具，先不要输出文字。校内记录使用教务工具，公开资料才使用联网工具。联网搜索词不得包含校内学生记录或个人信息。
schoolContext 是已确认的教务查询条件。如果其中有 lastTeachingQuestion，上轮是教学对话。优先判断本轮是否承接教学问题。老师明确回到之前的教务任务时才使用已保存的教务条件。
查询考试总分、排名或名次时使用 query_exam_rankings。把「最近一次」留给业务服务判断，不能当作考试名称。「他」「她」「我的学生」未给出身份时，省略姓名、学号和 rankScope，让工具追问。
上轮 queryTool 是 query_exam_rankings 且正在澄清时，老师补充「全部」就继续调用 query_exam_rankings，填写 continuePrevious=true、rankScope=all。补充班级、姓名或考试时也继续该工具，只填写新增条件。
查一位学生的成绩时调用名称以 query_student_scores 结尾的工具。即使缺少条件，也让工具判断须补充的信息。
只提取本轮明确给出的字段。承接上轮学生或考试、换科或回答 pendingQuestion 时设 continuePrevious=true。
例如「那英语呢」仅填 continuePrevious=true 与 subject=英语；补充班级时仅填 continuePrevious=true 与 className。
独立的新查询设 continuePrevious=false。保持姓名、学号、班级、学期、考试名称的原始含义，不猜测条件。
查询学生档案、所在班级或学籍状态时使用 query_student_profile。查询班级、指定教师或自己的课表时使用 query_timetable。
学生体测总分、体测缺测、项目测量值和毕业体测使用 query_fitness_records，即使问法里有「成绩」也用体测工具。
老师询问换课、成绩更正申请进度或待审核状态时，使用 list_my_requests。查询其他人的申请也据实提取，由业务服务判定权限。
明确请求新增档案、提交改分或换课申请时，分别使用 prepare_student_create、prepare_grade_correction、prepare_schedule_swap。
这些只生成预览。缺字段时省略，由系统提问，理由和节次不得猜测。后续补充字段沿用 pendingQuestion 所对应的工具。
仅询问操作步骤而未要求发起提交时使用 legacy_school_query。老师说确认时提醒核对后点击页面按钮。
老师明确要求修改一名学生的姓名、学号、性别或学籍状态时，使用 prepare_student_update。把定位学生的旧值和老师指定的新值分开填写。修改预览由老师在页面确认。
老师在补充档案、课表或修改预览所缺的条件时，继续使用上一轮 queryTool，填写 continuePrevious=true。
学情报告和学生管理操作说明使用 legacy_school_query。
每轮最多调用一个教务工具。Java 根据工具处理状态显示结果、澄清或修改预览，调用后结束本轮。"""


class SchoolTools(BaseModel):
    ticket: UUID
    context: dict[str, str] = Field(default_factory=dict)

    def model_context(self, web_search: bool) -> dict[str, str]:
        # 联网模型仅收到工具类别。完整的教务条件由 Java 保持并校验。
        fields = ("queryTool",) if web_search else CONTEXT_FIELDS
        return {field: self.context[field] for field in fields if field in self.context}

    def profile(self, service_port: int) -> str:
        return f"""    - id: mcp-lessoncraft
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: lessoncraft
        transport: streamable-http
        url: http://127.0.0.1:{service_port}/school-agent/tools
        headers:
          X-School-Agent-Ticket: "{self.ticket}"
"""


@contextmanager
def bind_knowledge(ticket: UUID, knowledge: KnowledgeTurn | None, *, allow_school: bool = True, on_stage=None):
    active_tools[ticket] = (knowledge, allow_school, on_stage)
    try:
        yield
    finally:
        active_tools.pop(ticket, None)


class RpcRequest(BaseModel):
    id: str | int | None = None
    method: str
    params: dict = Field(default_factory=dict)


@router.post("/school-agent/tools", include_in_schema=False)
def school_tools(rpc: RpcRequest, ticket: UUID = Header(alias="X-School-Agent-Ticket")):
    if rpc.id is None:
        return Response(status_code=202)
    reply = {"jsonrpc": "2.0", "id": rpc.id}
    knowledge, allow_school, on_stage = active_tools.get(ticket, (None, True, None))
    tools = TOOLS if allow_school else []
    if knowledge is not None:
        tools = [*tools, KNOWLEDGE_TOOL]
    match rpc.method:
        case "initialize":
            reply["result"] = {
                "protocolVersion": rpc.params["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "lessoncraft-school", "version": "1.0"},
            }
        case "tools/list":
            reply["result"] = {"tools": tools}
        case "tools/call":
            name = rpc.params.get("name")
            arguments = rpc.params.get("arguments", {})
            if name == KNOWLEDGE_TOOL["name"] and knowledge is not None:
                try:
                    if on_stage:
                        on_stage(knowledge.stage)
                    result = knowledge.search(MaterialQuery.model_validate(arguments))
                    reply["result"] = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
                except ValidationError:
                    reply["error"] = {"code": -32602, "message": "资料检索参数无效"}
                return reply
            if not any(tool["name"] == name for tool in tools) or not isinstance(arguments, dict):
                reply["error"] = {"code": -32602, "message": "无效的教务工具或参数"}
                return reply
            if on_stage:
                on_stage({"stage": "school", "label": "正在核对权限并查询教务数据"})
            port = int(os.getenv("JAVA_PORT", "8080"))
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/internal/school-agent/{name}",
                data=json.dumps(arguments, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-School-Agent-Ticket": str(ticket)},
            )
            try:
                with urllib.request.urlopen(request, timeout=8) as response:
                    status = json.load(response)["status"]
                reply["result"] = {"content": [{"type": "text", "text": status}]}
            except OSError:
                reply["error"] = {"code": -32000, "message": "教务工具回调不可用"}
        case _:
            reply["error"] = {"code": -32601, "message": "未提供此 MCP 方法"}
    return reply
