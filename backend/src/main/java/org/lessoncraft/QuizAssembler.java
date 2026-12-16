package org.lessoncraft;

import org.springframework.stereotype.Service;

import java.util.*;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class QuizAssembler {
    private static final List<String> LEVELS = List.of("基础", "进阶", "挑战");
    static final Map<String, String> TYPES = Map.of("single", "选择题", "multiple", "多选题",
        "blank", "填空题", "judge", "判断题", "open", "解答题", "composite", "复合材料题", "essay", "写作题");
    private static final List<Section> CHINESE_FINAL = List.of(
        new Section("积累选择", "single", 4, 3, ""), new Section("古诗文默写", "blank", 2, 5, ""),
        new Section("综合问答", "open", 2, 4, ""), new Section("现代文阅读", "composite", 2, 13, ""),
        new Section("古诗文阅读", "composite", 1, 14, ""), new Section("作文", "essay", 1, 50, ""));
    private static final List<Section> FINAL = List.of(new Section("选择题", "single", 10, 3, ""),
        new Section("填空题", "blank", 6, 3, ""), new Section("解答题", "open", 9, 8, ""));

    private final QuizBankStore bank;
    private final AiClient ai;

    QuizAssembler(QuizBankStore bank, AiClient ai) {
        this.bank = bank;
        this.ai = ai;
    }

    record Section(String title, String type, int count, int score, String difficulty) {
        Section {
            if (type == null || !TYPES.containsKey(type) || count < 1 || count > 100 || score < 1 || score > 1000)
                throw problem(400, "请核对大题题型、题量与分值");
            title = fallback(title, TYPES.get(type));
            difficulty = fallback(difficulty, "");
        }

        String level(int index) {
            if (!difficulty.isBlank()) return difficulty;
            // 未指定难度时，各大题按基础、进阶、挑战由浅入深。
            return LEVELS.get(index * 10 < count * 5 ? 0 : index * 10 < count * 8 ? 1 : 2);
        }

        int topicDistance(Map<String, Object> q) {
            var preferred = switch (title) {
                case "古诗文阅读" -> List.of("古诗鉴赏", "文言文阅读");
                case "现代文阅读" -> List.of("现代文阅读", "非连续性文本");
                case "古诗文默写" -> List.of("古诗文默写");
                default -> List.<String>of();
            };
            return Collections.disjoint(tags(q), preferred) ? 1 : 0;
        }
    }

    record Blueprint(String subject, String grade, String paperTitle, String paperCategory,
                     List<String> knowledgePoints, List<Section> sections, String mode,
                     Set<String> excludeIds, Set<String> excludeFingerprints, boolean fillGaps, boolean enrichMissing) {
        Blueprint {
            subject = fallback(subject, "初中数学");
            grade = fallback(grade, "");
            paperTitle = fallback(paperTitle, grade + subject + "期末试卷");
            paperCategory = fallback(paperCategory, "");
            mode = fallback(mode, "bank");
            if (!Set.of("bank", "variant", "ai").contains(mode)) throw problem(400, "组卷模式无效");
            if (sections == null || sections.isEmpty()) sections = "初中语文".equals(subject) ? CHINESE_FINAL : FINAL;
            if (sections.stream().anyMatch(Objects::isNull) || sections.stream().mapToInt(Section::count).sum() > 100)
                throw problem(400, "请提供有效分组，全卷最多 100 题");
            knowledgePoints = clean(knowledgePoints);
        }
    }

    record Current(String id, String fingerprint, String parentId, String subject, String grade,
                   String type, Integer score, String difficulty, List<String> knowledgePoints) {}

    record Swap(Current question, String subject, String grade, String paperCategory,
                String type, Integer score, String difficulty, List<String> knowledgePoints,
                Set<String> excludeIds, Set<String> excludeFingerprints) {}

    private static String fallback(String value, String other) {
        return value == null || value.isBlank() ? other : value.strip();
    }

    private static List<String> clean(List<String> points) {
        return points == null ? List.of() : points.stream().filter(Objects::nonNull).map(String::strip)
            .filter(s -> !s.isEmpty()).distinct().toList();
    }

    @SuppressWarnings("unchecked")
    private static List<String> tags(Map<String, Object> q) {
        return (List<String>) q.getOrDefault("knowledgePoints", List.of());
    }

    private static class Selection {
        final Set<String> ids = new HashSet<>();
        final Set<String> fingerprints = new HashSet<>();
        final Map<String, Integer> coverage = new LinkedHashMap<>();

        Selection(Set<String> excludeIds, Set<String> excludeFingerprints) {
            if (excludeIds != null) ids.addAll(excludeIds);
            if (excludeFingerprints != null) fingerprints.addAll(excludeFingerprints);
        }

        boolean available(Map<String, Object> q) {
            return !ids.contains(text(q, "id")) && !fingerprints.contains(text(q, "fingerprint"));
        }

        void exclude(Map<String, Object> q) {
            ids.add(text(q, "id"));
            fingerprints.add(text(q, "fingerprint"));
        }

        int usage(Map<String, Object> q, List<String> targets) {
            var counts = tags(q).stream().filter(t -> targets.isEmpty() || targets.contains(t))
                .mapToInt(t -> coverage.getOrDefault(t, 0)).summaryStatistics();
            if (counts.getCount() == 0) return Integer.MAX_VALUE;
            // 指定考点时优先补齐覆盖，未指定时避免因冷门小标签而反复选中同一专题。
            return targets.isEmpty() ? counts.getMax() : counts.getMin();
        }

        void include(Map<String, Object> q) {
            exclude(q);
            for (String tag : tags(q)) coverage.merge(tag, 1, Integer::sum);
        }

        double uncoveredWeight(Map<String, Object> q, Map<String, Integer> later) {
            double weight = 0;
            for (String tag : tags(q)) {
                if (!coverage.containsKey(tag) && later.containsKey(tag)) weight += 1.0 / (1 + later.get(tag));
            }
            return weight;
        }
    }

    private static int distance(String actual, String target) {
        if (target.isBlank() || actual.equals(target)) return 0;
        int a = LEVELS.indexOf(actual), b = LEVELS.indexOf(target);
        return a < 0 || b < 0 ? LEVELS.size() : Math.abs(a - b);
    }

    private static Comparator<Map<String, Object>> fit(String difficulty, int score) {
        return Comparator.<Map<String, Object>>comparingInt(q -> distance(text(q, "difficulty"), difficulty))
            .thenComparingInt(q -> Math.abs(((Number) q.get("score")).intValue() - score));
    }

    @SuppressWarnings("unchecked")
    private List<Map<String, Object>> candidates(String subject, String grade, String category, String type,
                                                List<String> points) {
        // 复用题库的参数化标签查询，难度和分值按接近程度排序，避免硬过滤造成假缺口。
        var result = new ArrayList<Map<String, Object>>();
        int offset = 0;
        while (true) {
            var page = bank.search(subject, grade, category, type, "", points, "", 200, offset);
            var rows = (List<Map<String, Object>>) page.get("items");
            result.addAll(rows);
            offset += rows.size();
            if (rows.isEmpty() || offset >= ((Number) page.get("total")).longValue()) return result;
        }
    }

    private static boolean fitsScore(Map<String, Object> item, int score) {
        return score == 0 || !"composite".equals(item.get("type"))
            || item.get("subQuestions") instanceof List<?> parts && !parts.isEmpty() && parts.size() <= score;
    }

    @SuppressWarnings("unchecked")
    private static void assignScore(Map<String, Object> item, int score) {
        if ("composite".equals(item.get("type"))) {
            // 导语中的原卷题号与总分会和新卷冲突，只处理首行，保留正文中的数字。
            String stem = text(item, "stem");
            int end = stem.indexOf('\n');
            String lead = end < 0 ? stem : stem.substring(0, end);
            if (lead.matches(".*(?:阅读|完成|鉴赏|小题).*")) {
                lead = lead.replaceFirst("^[（(][一二三四五六七八九十]+[）)]\\s*", "")
                    .replaceFirst("[（(]\\s*(?:共计?)?\\s*\\d+\\s*分\\s*[）)]\\s*$", "")
                    .replaceFirst("完成\\s*第?\\d+\\s*[-—~至～]\\s*\\d+\\s*题", "完成下列小题");
                item.put("stem", lead + (end < 0 ? "" : stem.substring(end)));
            }
        }
        if (score == 0 || Objects.equals(item.get("score"), score)) return;
        item.put("score", score);
        if (!"composite".equals(item.get("type"))) return;
        var parts = (List<Map<String, Object>>) item.get("subQuestions");
        int weight = parts.stream().mapToInt(p -> (int) p.get("score")).sum();
        int remaining = score;
        var adjusted = new ArrayList<Map<String, Object>>();
        // 按原分值比例分摊，给后续每问至少留一分，不修改题库候选。
        for (var part : parts) {
            int original = (int) part.get("score");
            int share = (int) Math.round((double) remaining * original / weight);
            int points = Math.max(1, Math.min(share, remaining - parts.size() + adjusted.size() + 1));
            var copy = new LinkedHashMap<>(part);
            copy.put("score", points);
            adjusted.add(copy);
            remaining -= points;
            weight -= original;
        }
        item.put("subQuestions", adjusted);
    }

    List<Map<String, Object>> swap(Swap request) {
        Current q = request.question;
        var used = new Selection(request.excludeIds, request.excludeFingerprints);
        if (q != null) {
            used.ids.add(q.id);
            used.ids.add(q.parentId);
            used.fingerprints.add(q.fingerprint);
        }
        String subject = fallback(request.subject, fallback(q == null ? null : q.subject, "初中数学"));
        String grade = fallback(request.grade, fallback(q == null ? null : q.grade, ""));
        String type = fallback(request.type, fallback(q == null ? null : q.type, ""));
        if (!TYPES.containsKey(type)) throw problem(400, "请指定换题题型");
        var points = clean(request.knowledgePoints == null && q != null ? q.knowledgePoints : request.knowledgePoints);
        if (points.isEmpty()) return List.of();
        int score = request.score != null ? request.score : q != null && q.score != null ? q.score : 0;
        if (score < 0 || score > 1000) throw problem(400, "请核对换题分值");
        String difficulty = fallback(request.difficulty, fallback(q == null ? null : q.difficulty, ""));
        return candidates(subject, grade, fallback(request.paperCategory, ""), type, points).stream()
            .filter(used::available).filter(item -> fitsScore(item, score))
            .sorted(Comparator.<Map<String, Object>>comparingLong(item ->
                -tags(item).stream().filter(points::contains).count()).thenComparing(fit(difficulty, score)))
            .limit(5).map(item -> {
                assignScore(item, score);
                return item;
            }).toList();
    }

    @SuppressWarnings("unchecked")
    private int enrich(List<Map<String, Object>> questions, int start) {
        int enriched = 0;
        for (int i = start; i < questions.size(); i++) {
            var item = questions.get(i);
            if (!Boolean.TRUE.equals(item.get("needsExplanation")) && !text(item, "explanation").isBlank()
                && !missingPartExplanation(item)) continue;
            var reply = ai.json("/quiz/enrich", Map.of("question", item));
            if (Boolean.TRUE.equals(reply.get("applied"))) {
                questions.set(i, (Map<String, Object>) reply.get("question"));
                enriched++;
            }
        }
        return enriched;
    }

    private static boolean missingPartExplanation(Map<String, Object> item) {
        return "composite".equals(item.get("type")) && item.get("subQuestions") instanceof List<?> parts
            && parts.stream().anyMatch(p -> p instanceof Map<?, ?> part
                && Objects.toString(part.get("explanation"), "").isBlank());
    }

    @SuppressWarnings("unchecked")
    Map<String, Object> fromPaper(Map<String, Object> source, String strategy, String grade,
                                   String paperTitle, boolean enrichMissing) {
        String subject = text(source, "subject");
        String targetGrade = fallback(grade, text(source, "grade"));
        String originalTitle = text(source, "paperTitle");
        var slots = (List<Map<String, Object>>) source.get("slots");
        var sections = (List<Map<String, Object>>) source.get("sections");
        var originals = new HashSet<String>();
        for (var slot : slots) originals.add(text(slot, "fingerprint"));
        var used = new Selection(null, originals);
        var questions = new ArrayList<Map<String, Object>>();
        record Pool(String grade, String type) {}
        var pools = new HashMap<Pool, List<Map<String, Object>>>();
        var grades = targetGrade.isBlank() ? List.of("") : List.of(targetGrade, "");
        int variants = 0, unmatched = 0, total = 0;
        for (var slot : slots) {
            String type = text(slot, "type");
            String level = text(slot, "difficulty");
            int score = ((Number) slot.get("score")).intValue();
            var points = tags(slot);
            Map<String, Object> item = null;
            if (strategy.equals("bank_first")) {
                var ranking = fit(level, score)
                    .thenComparingLong(q -> -tags(q).stream().filter(points::contains).count())
                    .thenComparingInt(q -> used.usage(q, points));
                for (String candidateGrade : grades) {
                    var pool = pools.computeIfAbsent(new Pool(candidateGrade, type),
                        key -> candidates(subject, key.grade(), "", key.type(), List.of()));
                    item = pool.stream().filter(used::available).filter(q -> fitsScore(q, score))
                        .filter(q -> points.isEmpty() || !Collections.disjoint(tags(q), points))
                        .min(ranking).orElse(null);
                    if (item != null) break;
                }
            }
            if (item == null) {
                slot.put("grade", targetGrade);
                slot.put("id", slot.get("fingerprint"));
                var reply = ai.json("/quiz/variant", Map.of("question", slot));
                item = (Map<String, Object>) reply.get("question");
                // 离线变式会回传母题。仿出必须整卷换新，不能以母题或缺题交付。
                if (!Boolean.TRUE.equals(reply.get("applied")) || item == null || !type.equals(item.get("type"))
                    || text(item, "fingerprint").isBlank() || !used.available(item)) {
                    throw problem(422, "第 " + slot.get("questionNo") + " 题未得到不重复的变式，请检查模型或补充题库");
                }
                variants++;
            }
            var question = new LinkedHashMap<>(item);
            assignScore(question, score);
            if (!level.equals(question.get("difficulty"))) unmatched++;
            used.include(question);
            questions.add(question);
            total += score;
        }
        int enriched = enrichMissing ? enrich(questions, 0) : 0;
        for (var section : sections) section.put("actualCount", section.get("count"));
        int replaced = questions.size() - variants;
        var stats = Map.of("mode", strategy, "plannedScore", total, "bank", replaced, "variants", variants,
            "generated", 0, "enriched", enriched, "difficultyFallbacks", unmatched, "coverage", used.coverage);
        var paper = new LinkedHashMap<String, Object>();
        paper.put("title", fallback(paperTitle, originalTitle + "（仿卷）"));
        paper.put("subject", subject);
        paper.put("grade", targetGrade);
        paper.put("totalScore", total);
        paper.put("sections", sections);
        paper.put("questions", questions);
        paper.put("gaps", List.of());
        paper.put("stats", stats);
        paper.put("sourcePaperTitle", originalTitle);
        paper.put("sourceFingerprints", originals);
        paper.put("replacedFromBank", replaced);
        paper.put("generatedVariants", variants);
        return paper;
    }

    @SuppressWarnings("unchecked")
    Map<String, Object> assemble(Blueprint plan) {
        var used = new Selection(plan.excludeIds, plan.excludeFingerprints);
        var questions = new ArrayList<Map<String, Object>>();
        var sections = new ArrayList<Map<String, Object>>();
        var gaps = new ArrayList<Map<String, Object>>();
        var pools = new HashMap<String, List<Map<String, Object>>>();
        for (Section section : plan.sections) {
            pools.computeIfAbsent(section.type, type ->
                candidates(plan.subject, plan.grade, plan.paperCategory, type, plan.knowledgePoints));
        }
        int variants = 0, enriched = 0, generated = 0, total = 0, planned = 0, unmatched = 0;
        for (Section section : plan.sections) {
            var pool = pools.get(section.type);
            int start = questions.size();
            planned += section.count * section.score;
            if (!plan.mode.equals("ai")) {
                // 后续题型的候选越少，当前越应优先覆盖，避免把仅有选择题的考点留给解答题。
                var later = new HashMap<String, Integer>();
                plan.knowledgePoints.forEach(t -> later.put(t, 0));
                if (!later.isEmpty()) {
                    plan.sections.stream().skip(sections.size() + 1L).map(Section::type).distinct()
                        .flatMap(type -> pools.get(type).stream()).filter(used::available)
                        .forEach(q -> tags(q).forEach(t -> later.computeIfPresent(t, (k, n) -> n + 1)));
                }
                for (int i = 0; i < section.count; i++) {
                    String level = section.level(i);
                    var ranking = Comparator.comparingInt(section::topicDistance)
                        .thenComparingInt(q -> used.usage(q, plan.knowledgePoints))
                        .thenComparingDouble(q -> -used.uncoveredWeight(q, later))
                        .thenComparing(fit(level, section.score));
                    var best = pool.stream().filter(used::available).filter(q -> fitsScore(q, section.score)).min(ranking);
                    if (best.isEmpty()) break;
                    var item = new LinkedHashMap<>(best.get());
                    used.exclude(item);
                    assignScore(item, section.score);
                    if (!level.equals(item.get("difficulty"))) unmatched++;
                    if (plan.mode.equals("variant")) {
                        var reply = ai.json("/quiz/variant", Map.of("question", item));
                        if (Boolean.TRUE.equals(reply.get("applied"))) {
                            var variant = (Map<String, Object>) reply.get("question");
                            if (!used.available(variant)) continue;
                            item = new LinkedHashMap<>(variant);
                            variants++;
                        }
                    }
                    used.include(item);
                    questions.add(item);
                }
            }
            int actual = questions.size() - start;
            if (actual < section.count && (plan.fillGaps || plan.mode.equals("ai"))) {
                while (actual < section.count) {
                    String level = section.level(actual);
                    int count = 1;
                    while (count < 20 && actual + count < section.count && level.equals(section.level(actual + count)))
                        count++;
                    var targets = plan.knowledgePoints.stream()
                        .sorted(Comparator.comparingInt(t -> used.coverage.getOrDefault(t, 0))).limit(count).toList();
                    var samples = pool.stream().filter(q -> targets.isEmpty() || !Collections.disjoint(tags(q), targets))
                        .sorted(fit(level, section.score)).limit(3).toList();
                    var reply = ai.json("/quiz/fill-gaps", Map.of("subject", plan.subject, "grade", plan.grade,
                        "knowledgePoints", targets, "type", section.type, "count", count,
                        "difficulty", level, "score", section.score, "sampleQuestions", samples, "notes", section.title));
                    var batch = (List<Map<String, Object>>) reply.get("questions");
                    int before = actual;
                    for (var item : batch) {
                        if (!used.available(item)) continue;
                        used.include(item);
                        questions.add(item);
                        generated++;
                        actual++;
                    }
                    if (actual - before < count) break;
                }
            }
            if (plan.enrichMissing) {
                enriched += enrich(questions, start);
            }
            total += actual * section.score;
            if (actual < section.count) gaps.add(Map.of("sectionIndex", sections.size(), "title", section.title,
                "type", section.type, "count", section.count - actual, "score", section.score));
            sections.add(Map.of("title", section.title, "type", section.type, "count", section.count,
                "score", section.score, "difficulty", section.difficulty, "actualCount", actual,
                "totalScore", actual * section.score));
        }
        var stats = Map.of("mode", plan.mode, "plannedScore", planned, "bank", questions.size() - generated - variants,
            "variants", variants, "generated", generated, "enriched", enriched, "difficultyFallbacks", unmatched,
            "coverage", used.coverage);
        return Map.of("title", plan.paperTitle, "subject", plan.subject, "grade", plan.grade, "totalScore", total,
            "sections", sections, "questions", questions, "gaps", gaps, "stats", stats);
    }
}
