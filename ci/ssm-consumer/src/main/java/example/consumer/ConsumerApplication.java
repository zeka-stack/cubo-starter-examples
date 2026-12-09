package example.consumer;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/** 批次 0 的独立业务应用，使用常规 Boot 入口检验 SSM 的自动装配。 */
@SpringBootApplication
public class ConsumerApplication {

    /** 显式指定业务启动类，保持与下游应用相同的扫描范围。 */
    public static void main(String[] args) {
        SpringApplication.run(ConsumerApplication.class, args);
    }
}
