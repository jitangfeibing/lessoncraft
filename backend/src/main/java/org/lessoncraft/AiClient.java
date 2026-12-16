package org.lessoncraft;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.io.*;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;

import static org.lessoncraft.ApiProblem.problem;

@Component
class AiClient {
    private static final String AGENT_PATH = "/agent";
    private static final Duration REQUEST_TIMEOUT = Duration.ofSeconds(240);
    private final HttpClient http = HttpClient.newBuilder()
        .connectTimeout(Duration.ofSeconds(5))
        .version(HttpClient.Version.HTTP_1_1)
        .build();
    private final RecordStore store;
    private final String ai;

    AiClient(RecordStore store, @Value("${lessoncraft.ai-url}") String ai) {
        this.store = store;
        this.ai = ai;
    }

    BufferedReader streamAgent(Object data) throws IOException {
        try {
            var response = http.send(request(AGENT_PATH, data), HttpResponse.BodyHandlers.ofInputStream());
            if (response.statusCode() != 200) {
                try (InputStream body = response.body()) {
                    Object detail = store.decode(new String(body.readAllBytes(), StandardCharsets.UTF_8)).get("detail");
                    throw problem(502, detail instanceof String message ? message : "AI 服务无法开始生成");
                }
            }
            return new BufferedReader(new InputStreamReader(response.body(), StandardCharsets.UTF_8));
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw problem(502, "AI 请求被中断");
        }
    }

    Map<String, Object> extract(MultipartFile file) {
        return upload("/extract", file);
    }

    Map<String, Object> upload(String path, MultipartFile file) {
        String suffix = Optional.ofNullable(file.getOriginalFilename()).orElse("").replaceFirst("^.*(?=\\.)", "");
        if (!suffix.matches("\\.[a-zA-Z0-9]{1,5}")) throw problem(415, "无效的附件类型");
        String border = "lessoncraft-" + UUID.randomUUID();
        try {
            var publisher = HttpRequest.BodyPublishers.concat(
                HttpRequest.BodyPublishers.ofString("--" + border + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"file" + suffix + "\"\r\n\r\n"),
                HttpRequest.BodyPublishers.ofByteArray(file.getBytes()),
                HttpRequest.BodyPublishers.ofString("\r\n--" + border + "--\r\n"));
            HttpRequest req = HttpRequest.newBuilder(URI.create(ai + path)).timeout(REQUEST_TIMEOUT)
                .header("Content-Type", "multipart/form-data; boundary=" + border).POST(publisher).build();
            return store.decode(new String(call(req).body(), StandardCharsets.UTF_8));
        } catch (IOException ex) {
            throw problem(422, "读取附件失败");
        }
    }

    ResponseEntity<byte[]> export(String format, Map<String, Object> body) {
        if (!Set.of("docx", "pptx", "xlsx").contains(format)) throw problem(400, "无效的导出格式");
        return download(request("/export/" + format, body));
    }

    ResponseEntity<byte[]> slideTemplate(String id) {
        return download(request("/slides/templates/" + id + "/file", null));
    }

    ResponseEntity<StreamingResponseBody> media(String path) {
        try {
            var response = http.send(request(path, null), HttpResponse.BodyHandlers.ofInputStream());
            if (response.statusCode() != 200) {
                try (InputStream input = response.body()) {
                    Object detail = store.decode(new String(input.readAllBytes(), StandardCharsets.UTF_8)).get("detail");
                    throw problem(response.statusCode(), detail instanceof String message ? message : "素材无法读取");
                }
            }
            StreamingResponseBody body = output -> {
                try (InputStream input = response.body()) {
                    input.transferTo(output);
                }
            };
            var result = ResponseEntity.ok().contentType(MediaType.parseMediaType(
                response.headers().firstValue("content-type").orElse("application/octet-stream")));
            response.headers().firstValueAsLong("content-length").ifPresent(result::contentLength);
            return result.body(body);
        } catch (IOException ex) {
            throw problem(502, "素材服务连接失败");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw problem(502, "素材读取已中断");
        }
    }

    private ResponseEntity<byte[]> download(HttpRequest request) {
        var result = call(request);
        return ResponseEntity.ok().contentType(MediaType.parseMediaType(result.headers().firstValue("content-type").orElse("application/octet-stream"))).body(result.body());
    }

    Map<String, Object> json(String path, Object data) {
        return store.decode(new String(call(request(path, data)).body(), StandardCharsets.UTF_8));
    }

    Map<String, Object> slideJob(String path, Object data, String owner) {
        var req = HttpRequest.newBuilder(request(path, data), (name, value) -> true)
            .header("X-Slide-Owner", owner).build();
        return store.decode(new String(call(req).body(), StandardCharsets.UTF_8));
    }

    private HttpRequest request(String path, Object data) {
        var builder = HttpRequest.newBuilder(URI.create(ai + path)).timeout(REQUEST_TIMEOUT);
        return data == null ? builder.GET().build() : builder.header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString(store.encode(data))).build();
    }

    private HttpResponse<byte[]> call(HttpRequest request) {
        try {
            var response = http.send(request, HttpResponse.BodyHandlers.ofByteArray());
            if (response.statusCode() / 100 != 2) {
                Object detail = store.decode(new String(response.body(), StandardCharsets.UTF_8)).get("detail");
                throw problem(response.statusCode(), detail instanceof String msg ? msg : "AI 服务无法处理该请求");
            }
            return response;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw problem(502, "AI 请求被中断");
        } catch (IOException | IllegalStateException ex) {
            throw problem(502, "无法连接 Python AI 服务");
        }
    }

}
