package org.lessoncraft;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.Map;
import java.util.Objects;

class ApiProblem extends RuntimeException {
    final int status;

    private ApiProblem(int status, String message) {
        super(message);
        this.status = status;
    }

    static ApiProblem problem(int status, String message) {
        return new ApiProblem(status, message);
    }

    static String text(Map<String, Object> values, String key) {
        return Objects.toString(values.get(key), "");
    }
}

@RestControllerAdvice
class ApiErrorAdvice {
    @ExceptionHandler(ApiProblem.class)
    ResponseEntity<Map<String, String>> handle(ApiProblem error) {
        return ResponseEntity.status(error.status).body(Map.of("message", error.getMessage()));
    }
}
