import { MessageCircle, NotebookPen, Presentation, ListChecks, FileCheck2, Clapperboard, LayoutDashboard,
  Users, GraduationCap, CalendarDays, Repeat2, ClipboardPen, Award, Activity, HeartPulse, Shield, Sparkles,
  BookOpen, FolderOpen, PencilRuler } from 'lucide-vue-next'

export const teaching = [
  { id: 'chat', label: '智能对话', icon: MessageCircle },
  { id: 'lesson', label: '教案设计', icon: NotebookPen },
  { id: 'slides', label: 'PPT 生成', icon: Presentation },
  { id: 'quiz', label: 'AI 出题', icon: ListChecks },
  { id: 'essay', label: '作文评阅', icon: FileCheck2 },
  { id: 'micro', label: '微课制作', icon: Clapperboard, hiddenInNav: true, parent: 'slides' },
]
export const groups = [
  { label: '总览', pages: [{id: 'home', label: '教务首页', icon: LayoutDashboard}] },
  { label: '教学管理', pages: [
    {id: 'students', label: '学生管理', icon: Users}, {id: 'grades', label: '成绩管理', icon: GraduationCap},
    {id: 'timetable', label: '课表管理', icon: CalendarDays}, {id: 'swaps', label: '换课申请', icon: Repeat2},
    {id: 'corrections', label: '成绩更正', icon: ClipboardPen}, {id: 'remedial', label: '补考 / 重修', icon: BookOpen},
  ] },
  { label: '学生发展', pages: [
    {id: 'awards', label: '奖惩管理', icon: Award}, {id: 'behavior', label: '行为管理', icon: Activity},
    {id: 'fitness', label: '体测成绩', icon: HeartPulse},
  ] },
  { label: '教务助手', pages: [
    {id: 'comment', label: '学生评语', icon: Sparkles},
    {id: 'accounts', label: '账号管理', icon: Shield},
  ] },
]
export const allPages = [...teaching, ...groups.flatMap(g => g.pages)]
export const shortcuts = [
  { id: 'lesson', label: '设计一份教案', detail: '从教学目标到课堂活动', icon: NotebookPen, color: 'green' },
  { id: 'slides', label: '生成教学课件', detail: '从大纲到可下载的 PPT', icon: Presentation, color: 'blue' },
  { id: 'quiz', label: '生成课堂练习', detail: '设置题型、题量和难度', icon: PencilRuler, color: 'sand' },
]
export const chatExamples = [
  { label: '教学备课', prompt: '圆的周长和面积怎么讲？' },
  { label: '教学资料', prompt: '请从所选资料中提炼本课重难点，标出出处。' },
  { label: '教务查询', prompt: '查学号 S001 最近一次的成绩。' },
  { label: '业务办理', prompt: '新增学生林小禾，学号 QA5175，七年级 1 班，女，在读。' },
]
export const starter = {prompt: '介绍一下这个平台和当前对话栏', label: '认识课工坊工作台', icon: FolderOpen}

const years = ['六年级', '七年级', '八年级', '九年级', '高一', '高二', '高三']
const f = (key, label, type = 'text', options = []) => ({ key, label, type, options })
const optional = (field) => ({...field, optional:true})
const grade = f('grade', '年级', 'select', years)
const notes = f('notes', '补充要求', 'textarea')
const student = f('studentId', '学生', 'students')
const term = f('term', '学期')

export const tasks = {
  lesson: {description: '填写课程信息，生成包含教学目标、活动和评价的教案。', format: 'docx',
    fields: [f('title','课程名称'), grade, f('periods','课时','number'), f('knowledge','核心知识点'),
      f('goal','教学目标','textarea'), f('teachingContent','教学内容','textarea'), notes],
    sample: {title:'圆的周长与面积', grade:'六年级', periods:1, knowledge:'圆周率、半径与面积公式', goal:'能区分周长和面积，并解决简单生活问题。', notes:'安排小组测量体验。'} },
  slides: {description: '从教案或文档生成逐页课件，选择模板后预览和导出。', format: 'pptx',
    fields: [f('title','课件标题'), grade, f('outline','教学资料或大纲','textarea')] },
  comment: {description: '核对选定学期的记录，生成或手写评语。', format: 'docx' },
}

const description = {
  students: '维护学生档案、所在年级和班级。',
  grades: '录入并查看各学科成绩，支持筛选后导出。',
  timetable: '按班级或授课教师查看选定周的课表。',
  swaps: '选择同班、同学期的两节课。审批通过后在指定周交换。',
  corrections: '提交成绩调整申请，审批通过后更新原始成绩。',
  remedial: '关联原考成绩，登记后排期，结果分单独保存。',
  awards: '维护学生奖励和惩罚记录。',
  behavior: '记录学生课堂参与及其他日常表现。',
  fitness: '查看和维护学期或毕业体测记录。',
  accounts: '创建登录账号，配置岗位和任课范围，或重设密码。',
}
const fields = {
  students: [f('studentNo','学号'), f('name','学生姓名'), grade, f('className','班级'), f('gender','性别','select',['男','女','未填写']), f('status','学籍状态','select',['在读','转出','毕业'])],
  grades: [student, f('subject','学科'), f('score','原始分','decimal'), term, f('exam','考试名称')],
  timetable: [f('className','班级'), term, f('weekFrom','起始周','number'), f('weekTo','结束周','number'), f('parity','单双周','select',['每周','单周','双周']), f('day','星期','select',[1,2,3,4,5,6,7]), f('period','节次','select',[1,2,3,4,5,6,7,8,0]), f('subject','学科'), f('teacher','授课教师'), f('room','教室')],
  swaps: [f('week','调整周次','number'), f('slotId','原课次','timetable'), f('targetId','目标课次','timetable'), f('detail','换课原因','textarea')],
  corrections: [f('gradeId','原成绩','grades'), f('score','申请分数','decimal'), f('detail','更正理由','textarea')],
  remedial: [student, f('subject','学科'), f('type','类型','select',['补考','重修']), term, f('exam','对应考试'), f('status','状态','select',['待处理','进行中','已完成','已取消']), optional(f('scheduledOn','考试日期','date')), optional(f('arrangement','修读安排','textarea')), optional(f('score','结果成绩','decimal')), f('detail','原因','textarea')],
  awards: [student, f('type','类型','select',['奖励','惩罚']), f('detail','奖惩事由','textarea'), f('date','记录日期','date')],
  behavior: [student, f('type','行为类型','select',['课堂参与','考勤','卫生','其他']), f('detail','行为描述','textarea'), f('date','记录日期','date')],
  fitness: [student, term, f('type','类型','select',['学期','毕业']), optional(f('graduationYear','毕业年份','number')), f('score','总分','number'), optional(f('measuredOn','测试日期','date')), optional(f('height','身高 (cm)','decimal')), optional(f('weight','体重 (kg)','decimal')), optional(f('vitalCapacity','肺活量 (mL)','number')), optional(f('detail','评语'))],
  accounts: [f('username','用户名'), f('name','账号名称'), f('role','角色','select',['教师','班主任','级长','校长','副校长','管理员']), f('status','状态','select',['启用','停用']), optional(f('classNames','教务范围')), optional(f('password','设置密码（编辑时留空保留）','password'))],
}
export const collections = Object.fromEntries(Object.keys(fields).map(key => [key, { fields: fields[key], description: description[key] }]))
export const weekday = (day) => '周' + '一二三四五六日'[Number(day) - 1]
