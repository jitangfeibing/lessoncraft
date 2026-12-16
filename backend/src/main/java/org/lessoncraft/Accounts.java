package org.lessoncraft;

import jakarta.annotation.PostConstruct;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.*;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class Accounts {
    private static final int ROUNDS = 600_000;
    private static final Set<String> ROLES = Set.of("教师", "班主任", "级长", "校长", "副校长", "管理员");
    private final SecureRandom random = new SecureRandom();
    private final RecordStore store;
    private final SchoolClasses schoolClasses;
    private final String initialAdmin;
    private final String initialTeacher;

    Accounts(RecordStore store, SchoolClasses schoolClasses, @Value("${ADMIN_INITIAL_PASSWORD:}") String initialAdmin,
             @Value("${TEACHER_INITIAL_PASSWORD:}") String initialTeacher) {
        this.store = store;
        this.schoolClasses = schoolClasses;
        this.initialAdmin = initialAdmin;
        this.initialTeacher = initialTeacher;
    }

    @PostConstruct
    void initialize() {
        initializeAccount("admin", initialAdmin, "");
        initializeAccount("teacher", initialTeacher, "六年级 1 班");
        // 旧版新增账号没有凭据，保留资料，等待管理员设置用户名和密码。
        for (var row : store.list("accounts")) {
            if (!row.containsKey("username")) {
                row.put("username", row.get("id"));
                row.put("classNames", "");
                row.put("status", "停用");
                store.put("accounts", text(row, "id"), row);
            }
        }
    }

    private void initializeAccount(String id, String password, String classes) {
        Map<String, Object> row = store.require("accounts", id);
        if (row.containsKey("passwordHash")) return;
        if (password.length() < 10) throw new IllegalStateException("请在启动环境中设置初始账号密码");
        row.put("username", id);
        row.put("classNames", classes);
        credentials(row, password);
        row.put("scopeVersion", UUID.randomUUID().toString());
        store.put("accounts", id, row);
    }

    Optional<Map<String, Object>> find(String username) {
        return store.list("accounts").stream().filter(row -> username.equals(text(row, "username"))).findFirst();
    }

    Map<String, Object> authenticate(String username, String password) {
        var row = find(username).orElseThrow(() -> problem(401, "用户名或密码错误"));
        if (password.length() > 128 || !row.containsKey("passwordHash") || !matches(row, password))
            throw problem(401, "用户名或密码错误");
        if (!"启用".equals(row.get("status"))) throw problem(403, "账号已停用");
        return row;
    }

    synchronized Map<String, Object> save(String id, Map<String, Object> body, boolean update) {
        Map<String, Object> old = update ? store.require("accounts", id) : Map.of();
        String username = text(body, "username").trim().toLowerCase(Locale.ROOT);
        String name = text(body, "name").trim();
        String role = text(body, "role");
        String status = text(body, "status");
        String password = text(body, "password");
        if (!username.matches("[a-z0-9_.-]{3,40}") || name.isBlank() || name.length() > 100
            || !ROLES.contains(role) || !Set.of("启用", "停用").contains(status))
            throw problem(400, "请填写账号名称、3–40 位用户名及有效角色和状态");
        if ("admin".equals(id) && (!"管理员".equals(role) || !"启用".equals(status)))
            throw problem(409, "初始管理员必须保持启用");
        if (find(username).filter(row -> !id.equals(row.get("id"))).isPresent()) throw problem(409, "该用户名已被使用");
        if ((!old.containsKey("passwordHash") && password.isBlank()) || (!password.isBlank() && (password.length() < 10 || password.length() > 128)))
            throw problem(400, "密码长度需要为 10–128 个字符");

        Map<String, Object> scopes = scopes(role, body, old);
        Map<String, Object> row = new LinkedHashMap<>(old);
        row.putAll(Map.of("username", username, "name", name, "role", role, "status", status));
        row.putAll(scopes);
        if (!password.isBlank()) credentials(row, password);
        if (!role.equals(old.get("role")) || !classNames(text(scopes, "classNames")).equals(classNames(text(old, "classNames")))
            || !teachingAssignments(scopes).equals(teachingAssignments(old))
            || !text(scopes, "homeroomClassId").equals(text(old, "homeroomClassId"))
            || !text(scopes, "managedGrade").equals(text(old, "managedGrade"))) {
            row.put("scopeVersion", UUID.randomUUID().toString());
            row.put("authVersion", UUID.randomUUID().toString());
        }
        if (!status.equals(old.get("status"))) row.put("authVersion", UUID.randomUUID().toString());
        return publicView(store.put("accounts", id, row));
    }

    private Map<String, Object> scopes(String role, Map<String, Object> body, Map<String, Object> old) {
        var catalog = schoolClasses.byName();
        Set<String> classIds = new HashSet<>();
        for (var classroom : catalog.values()) classIds.add(classroom.id());
        boolean instructor = Set.of("教师", "班主任").contains(role);
        Set<TeachingAssignment> assignments = instructor ? teachingAssignments(body) : Set.of();
        for (var assignment : assignments) {
            if (!classIds.contains(assignment.classId()) || assignment.subject().isBlank() || assignment.subject().length() > 80)
                throw problem(400, "任课分配须填写有效班级和科目");
        }
        String homeroom = "班主任".equals(role) ? text(body, "homeroomClassId").strip() : "";
        if ("班主任".equals(role) && !classIds.contains(homeroom))
            throw problem(400, "请选择班主任负责的班级");
        String grade = "级长".equals(role) ? text(body, "managedGrade").strip() : "";
        if ("级长".equals(role) && catalog.values().stream().noneMatch(row -> row.grade().equals(grade)))
            throw problem(400, "请选择级长负责的年级");

        // 旧账号的班级名单只用于查学生；配置任课后以实际任课分配为准。
        Set<String> oldClasses = classNames(text(old, "classNames"));
        Set<String> studentClasses = Set.of();
        if ("教师".equals(role) && assignments.isEmpty()) {
            studentClasses = body.containsKey("classNames") && !body.containsKey("teachingAssignments")
                ? classNames(text(body, "classNames")) : oldClasses;
            if (studentClasses.isEmpty() || !catalog.keySet().containsAll(studentClasses))
                throw problem(400, "请为教师配置任课班级和科目");
        }
        List<Map<String, String>> storedAssignments = assignments.stream()
            .map(row -> Map.of("classId", row.classId(), "subject", row.subject())).toList();
        return Map.of("classNames", String.join("，", studentClasses), "teachingAssignments", storedAssignments,
            "homeroomClassId", homeroom, "managedGrade", grade);
    }

    static Set<TeachingAssignment> teachingAssignments(Map<String, Object> row) {
        if (!row.containsKey("teachingAssignments")) return Set.of();
        if (!(row.get("teachingAssignments") instanceof List<?> values) || values.size() > 300)
            throw problem(400, "任课分配格式有误");
        Set<TeachingAssignment> assignments = new LinkedHashSet<>();
        for (Object value : values) {
            if (!(value instanceof Map<?, ?> assignment)) throw problem(400, "任课分配格式有误");
            String classId = Objects.toString(assignment.get("classId"), "").strip();
            String subject = Objects.toString(assignment.get("subject"), "").strip();
            assignments.add(new TeachingAssignment(classId, subject));
        }
        return assignments;
    }

    record TeachingAssignment(String classId, String subject) { }

    Map<String, Object> publicView(Map<String, Object> row) {
        Map<String, Object> view = new LinkedHashMap<>(row);
        for (String field : List.of("salt", "passwordHash", "authVersion", "scopeVersion")) view.remove(field);
        return view;
    }

    static Set<String> classNames(String text) {
        Set<String> names = new LinkedHashSet<>();
        for (String value : text.split("[,，、\\n]")) {
            if (!value.isBlank()) names.add(value.strip());
        }
        return names;
    }

    private void credentials(Map<String, Object> row, String password) {
        byte[] salt = new byte[16];
        random.nextBytes(salt);
        row.put("salt", Base64.getEncoder().encodeToString(salt));
        row.put("passwordHash", Base64.getEncoder().encodeToString(hash(password, salt)));
        row.put("authVersion", UUID.randomUUID().toString());
    }

    private boolean matches(Map<String, Object> row, String password) {
        byte[] salt = Base64.getDecoder().decode(text(row, "salt"));
        return MessageDigest.isEqual(hash(password, salt), Base64.getDecoder().decode(text(row, "passwordHash")));
    }

    private byte[] hash(String password, byte[] salt) {
        PBEKeySpec spec = new PBEKeySpec(password.toCharArray(), salt, ROUNDS, 256);
        try {
            return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("无法校验密码", ex);
        } finally {
            spec.clearPassword();
        }
    }
}
