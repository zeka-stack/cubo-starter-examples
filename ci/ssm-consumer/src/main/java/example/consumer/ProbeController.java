package example.consumer;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Select;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/** 通过真正的 HTTP 分派、Mapper 代理和数据库连接检查组合器的消费路径。 */
@RestController
public class ProbeController {
    private final ProbeMapper mapper;

    public ProbeController(ProbeMapper mapper) {
        this.mapper = mapper;
    }

    /** 文本响应只验证 SSM 通路，REST JSON 包装契约由后续批次独立验收。 */
    @GetMapping(value = "/probe", produces = "text/plain")
    public String probe() {
        return "db-" + mapper.probe();
    }
}

/** 使用常量查询，避免冒烟应用依赖业务表或迁移脚本。 */
@Mapper
interface ProbeMapper {
    @Select("SELECT 42")
    int probe();
}
