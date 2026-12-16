package org.lessoncraft;

import org.springframework.web.bind.annotation.*;

import java.util.*;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

import org.springframework.data.redis.core.RedisCallback;
import org.springframework.data.redis.core.StringRedisTemplate;
import java.time.Duration;

@RestController
@RequestMapping("/api")
class SessionApi {
    private final RecordStore store;
    private final StringRedisTemplate redis;
    private final AiClient ai;
    private final Accounts accounts;
    private final SchoolClasses classes;

    SessionApi(RecordStore store, StringRedisTemplate redis, AiClient ai, Accounts accounts, SchoolClasses classes) {
        this.store = store;
        this.redis = redis;
        this.ai = ai;
        this.accounts = accounts;
        this.classes = classes;
    }

    @GetMapping("/health")
    Map<String, Object> health() {
        String redisStatus = "offline";
        try {
            if ("PONG".equals(redis.execute((RedisCallback<String>) connection -> connection.ping()))) redisStatus = "ok";
        } catch (RuntimeException ignored) {
            // Redis 不可用时仍报告 Java 和 AI 的状态。
        }
        try {
            return Map.of("java", "ok", "redis", redisStatus, "ai", ai.json("/health", null));
        } catch (ApiProblem ex) {
            return Map.of("java", "ok", "redis", redisStatus, "ai", Map.of("status", "offline", "mode", "offline"));
        }
    }

    @PostMapping({"/session", "/auth/login"})
    Map<String, Object> signIn(@RequestBody Map<String, Object> body) {
        String username = text(body, "username").trim().toLowerCase(Locale.ROOT);
        if (!username.matches("[a-z0-9_.-]{3,40}")) throw problem(401, "用户名或密码错误");
        Map<String, Object> account = accounts.authenticate(username, text(body, "password"));
        String token = UUID.randomUUID().toString();
        redis.opsForValue().set(sessionKey(token), account.get("id") + ":" + account.get("authVersion"), Duration.ofHours(8));
        return Map.of("token", token, "user", accounts.publicView(account));
    }

    @GetMapping("/session")
    Map<String, Object> current(@RequestHeader(value = "Authorization", defaultValue = "") String auth) {
        return accounts.publicView(user(auth));
    }

    @DeleteMapping("/session")
    void signOut(@RequestHeader(value = "Authorization", defaultValue = "") String auth) {
        redis.delete(sessionKey(auth.replaceFirst("^Bearer ", "")));
    }

    Map<String, Object> user(String auth) {
        if (!auth.startsWith("Bearer ")) throw problem(401, "请登录工作台");
        String value = redis.opsForValue().get(sessionKey(auth.substring(7)));
        if (value == null || !value.contains(":")) throw problem(401, "登录已失效，请重新登录");
        String[] parts = value.split(":", 2);
        var account = store.find("accounts", parts[0]).orElseThrow(() -> problem(401, "账号不可用"));
        if (!parts[1].equals(account.get("authVersion")) || !"启用".equals(account.get("status")))
            throw problem(401, "登录已失效，请重新登录");
        return account;
    }

    ClassScope scope(String auth) {
        var account = user(auth);
        return new ClassScope(store, account, "管理员".equals(account.get("role")) ? Map.of() : classes.byName());
    }

    private String sessionKey(String token) { return "lessoncraft:session:" + token; }

    void admin(String auth) {
        if (!"管理员".equals(user(auth).get("role"))) throw problem(403, "请切换为管理员账号");
    }

}
