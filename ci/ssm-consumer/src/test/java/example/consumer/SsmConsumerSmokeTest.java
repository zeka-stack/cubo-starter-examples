package example.consumer;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.ActiveProfiles;

import static org.junit.jupiter.api.Assertions.assertEquals;

/** 用操作系统分配的端口访问 Tomcat 或 Undertow，防止 Mock MVC 掩盖启动失败。 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
                useMainMethod = SpringBootTest.UseMainMethod.ALWAYS)
@ActiveProfiles("smoke")
class SsmConsumerSmokeTest {

    @LocalServerPort
    int port;

    /** 只有 HTTP 与 MyBatis 查询同时成功，才会得到固定的探针结果。 */
    @Test
    void servesDatabaseProbe() throws Exception {
        HttpRequest request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/probe"))
            .timeout(Duration.ofSeconds(10)).GET().build();
        HttpResponse<String> response = HttpClient.newHttpClient()
            .send(request, HttpResponse.BodyHandlers.ofString());
        assertEquals(200, response.statusCode());
        assertEquals("db-42", response.body());
    }
}
