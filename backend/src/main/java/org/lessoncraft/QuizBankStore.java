package org.lessoncraft;

import jakarta.annotation.PostConstruct;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.util.*;

import static org.lessoncraft.ApiProblem.text;

@Repository
class QuizBankStore {
    private final JdbcTemplate db;
    private final RecordStore records;

    QuizBankStore(JdbcTemplate db, RecordStore records) {
        this.db = db;
        this.records = records;
    }

    @PostConstruct
    void initialize() {
        db.execute("""
            CREATE TABLE IF NOT EXISTS quiz_question (
                id VARCHAR(64) PRIMARY KEY,
                fingerprint VARCHAR(64) NOT NULL UNIQUE,
                subject VARCHAR(40) NOT NULL,
                grade VARCHAR(40) NOT NULL,
                paper_category VARCHAR(40) NOT NULL,
                paper_title VARCHAR(255) NOT NULL,
                question_type VARCHAR(24) NOT NULL,
                difficulty VARCHAR(24) NOT NULL,
                default_score INT NOT NULL,
                needs_explanation TINYINT(1) NOT NULL,
                payload JSON NOT NULL,
                created_at TIMESTAMP(6) DEFAULT CURRENT_TIMESTAMP(6),
                updated_at TIMESTAMP(6) DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
                INDEX ix_quiz_type (subject, grade, question_type, difficulty),
                INDEX ix_quiz_category (subject, grade, paper_category)
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin
            """);
        db.execute("""
            CREATE TABLE IF NOT EXISTS quiz_question_tag (
                question_id VARCHAR(64) NOT NULL,
                subject VARCHAR(40) NOT NULL,
                grade VARCHAR(40) NOT NULL,
                tag VARCHAR(100) NOT NULL,
                PRIMARY KEY (question_id, tag),
                INDEX ix_quiz_tag (subject, grade, tag, question_id),
                FOREIGN KEY (question_id) REFERENCES quiz_question(id) ON DELETE CASCADE
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin
            """);
    }

    @Transactional
    public Map<String, Integer> upsertBatch(List<Map<String, Object>> items) {
        int inserted = 0, updated = 0;
        // 同批相同指纹以最后一条为准，按指纹顺序加锁。
        var unique = new TreeMap<String, Map<String, Object>>();
        for (var item : items) unique.put(text(item, "fingerprint"), item);
        var existing = new HashMap<String, Map<String, Object>>();
        if (!unique.isEmpty()) {
            String slots = String.join(",", Collections.nCopies(unique.size(), "?"));
            db.query("SELECT fingerprint, id, payload FROM quiz_question WHERE fingerprint IN (" + slots
                + ") ORDER BY fingerprint FOR UPDATE", rs -> {
                    var row = records.decode(rs.getString("payload"));
                    row.put("id", rs.getString("id"));
                    existing.put(rs.getString("fingerprint"), row);
                }, unique.keySet().toArray());
        }
        var tags = new ArrayList<Object[]>();
        for (var item : unique.values()) {
            String fingerprint = text(item, "fingerprint");
            var previous = existing.get(fingerprint);
            var payload = new LinkedHashMap<>(item);
            String id = previous == null ? fingerprint : text(previous, "id");
            payload.put("id", id);
            if (payload.equals(previous)) continue;
            Object[] fields = {item.get("subject"), item.get("grade"), item.get("paperCategory"),
                item.get("paperTitle"), item.get("type"), item.get("difficulty"), item.get("score"),
                item.get("needsExplanation"), records.encode(payload), fingerprint, id};
            if (previous == null) {
                db.update("""
                    INSERT INTO quiz_question (subject, grade, paper_category, paper_title, question_type,
                        difficulty, default_score, needs_explanation, payload, fingerprint, id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, fields);
                inserted++;
            } else {
                db.update("""
                    UPDATE quiz_question SET subject=?, grade=?, paper_category=?, paper_title=?, question_type=?,
                        difficulty=?, default_score=?, needs_explanation=?, payload=? WHERE fingerprint=? AND id=?
                    """, fields);
                db.update("DELETE FROM quiz_question_tag WHERE question_id=?", id);
                updated++;
            }
            for (var tag : new LinkedHashSet<>((List<?>) item.get("knowledgePoints"))) {
                tags.add(new Object[]{id, item.get("subject"), item.get("grade"), tag});
            }
        }
        if (!tags.isEmpty()) {
            db.batchUpdate("INSERT INTO quiz_question_tag (question_id, subject, grade, tag) VALUES (?, ?, ?, ?)", tags);
        }
        return Map.of("inserted", inserted, "updated", updated,
            "skipped", items.size() - inserted - updated, "total", items.size());
    }

    Map<String, Object> facets(String subject, String grade) {
        var subjects = db.queryForList("SELECT DISTINCT subject FROM quiz_question ORDER BY subject", String.class);
        var args = new ArrayList<Object>();
        String where = " WHERE 1=1";
        if (!subject.isBlank()) {
            where += " AND subject=?";
            args.add(subject);
        }
        var grades = db.queryForList("SELECT DISTINCT grade FROM quiz_question" + where + " ORDER BY grade",
            String.class, args.toArray());
        if (!grade.isBlank()) {
            where += " AND grade=?";
            args.add(grade);
        }
        Object[] params = args.toArray();
        var categories = db.queryForList("SELECT DISTINCT paper_category FROM quiz_question" + where
            + " ORDER BY paper_category", String.class, params);
        return Map.of("subjects", subjects, "grades", grades, "paperCategories", categories,
            "questionTypes", db.queryForList("SELECT question_type AS value, COUNT(*) AS count FROM quiz_question"
                + where + " GROUP BY question_type ORDER BY question_type", params),
            "difficulties", db.queryForList("SELECT difficulty AS value, COUNT(*) AS count FROM quiz_question"
                + where + " GROUP BY difficulty ORDER BY difficulty", params),
            "knowledgePoints", db.queryForList("SELECT tag AS value, COUNT(*) AS count FROM quiz_question_tag"
                + where + " GROUP BY tag ORDER BY count DESC, tag LIMIT 120", params));
    }

    @Transactional(readOnly = true)
    public Map<String, Object> search(String subject, String grade, String paperCategory, String questionType,
                                      String difficulty, List<String> tags, String keyword, int limit, int offset) {
        var args = new ArrayList<Object>();
        String where = " FROM quiz_question q WHERE 1=1";
        var filters = Map.of("subject", subject, "grade", grade, "paper_category", paperCategory,
            "question_type", questionType, "difficulty", difficulty);
        for (var filter : filters.entrySet()) {
            if (!filter.getValue().isBlank()) {
                where += " AND " + filter.getKey() + "=?";
                args.add(filter.getValue());
            }
        }
        if (!tags.isEmpty()) {
            String slots = String.join(",", Collections.nCopies(tags.size(), "?"));
            where += " AND EXISTS (SELECT 1 FROM quiz_question_tag t WHERE t.question_id=q.id AND t.tag IN (" + slots + "))";
            args.addAll(tags);
        }
        if (!keyword.isBlank()) {
            where += """
                 AND (LOCATE(?, paper_title)>0 OR LOCATE(?, payload->>'$.stem')>0
                      OR LOCATE(?, payload->>'$.options')>0 OR LOCATE(?, payload->>'$.knowledgePoints')>0
                      OR LOCATE(?, payload->>'$.subQuestions[*].stem')>0 OR LOCATE(?, payload->>'$.subQuestions[*].options')>0)
                """;
            args.addAll(Collections.nCopies(6, keyword));
        }
        var total = db.queryForObject("SELECT COUNT(*)" + where, Long.class, args.toArray());
        args.add(limit);
        args.add(offset);
        var items = db.query("SELECT q2.payload FROM (SELECT q.id, q.updated_at" + where
                + " ORDER BY q.updated_at DESC, q.id LIMIT ? OFFSET ?) p"
                + " JOIN quiz_question q2 ON q2.id = p.id ORDER BY p.updated_at DESC, p.id",
            (rs, i) -> records.decode(rs.getString(1)), args.toArray());
        return Map.of("items", items, "total", total);
    }

    Optional<Map<String, Object>> findById(String id) {
        return db.query("SELECT payload FROM quiz_question WHERE id=?",
            (rs, i) -> records.decode(rs.getString(1)), id).stream().findFirst();
    }

    boolean deleteById(String id) {
        return db.update("DELETE FROM quiz_question WHERE id=?", id) > 0;
    }
}
