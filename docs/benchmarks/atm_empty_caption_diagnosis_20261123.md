# ATM小测两张原图空Caption诊断

## 数据证据

20230403_114939.jpg / asset_b14f25fcedea / obs_b7c7bf3d58de 与20231214_174750.jpg / asset_6e943e457a91 / obs_57960d110ea9 均为revision=1、confidence=0、所有语义字段空、created_at=updated_at。没有成功语义富集落库的迹象。图片可解码，实际可见内容分别为手持纸杯街景与学术海报。

## 只读模型复测

- 纸杯图：80.57秒；HTTP200，finish_reason=length，completion_tokens=2048，prompt_tokens=1281。模型前部已生成非空Caption，但ocr_text反复输出同一句中文，整包JSON达到输出上限后被截断。chat_json在finish_reason=length时直接返回None，因此没有任何语义字段落库。这是输出token上限，不是本次输入超过上下文容量。
- 海报图：首轮44.07秒、1046输出token，合法JSON，Caption非空；第二轮中文规范化41.21秒，模型输出JSON不合法，但代码保留首轮结果，所以整个observe成功。此次没有复现初始Caption失败。历史建库未保存逐素材原始响应/失败诊断，不能断言原始失败也是截断；能确定首轮没有获得可提交语义，具体格式错误/截断等原因仍未证实。

## 放大问题的代码路径

1. infrastructure/media/vlm_observer.py:chat_json：截断、非JSON输出均转None；截断/格式失败未在普通日志持久化逐素材原因。
2. OpenAIVlmObserver.observe：首轮None立即结束，不进入后续空语义恢复提示词。
3. application/media/observe_asset.py:commit：None跳过enrich，留下初始观察。
4. application/media/import_assets.py:commit_image：观察失败继续使用初始观察，其他流水线仍可完成，原图标记processed。

## 建议（本轮未修改）

约束OCR输出量和重复生成；Caption与长OCR分开预算/调用，避免OCR失败连带丢弃描述；首轮截断或格式失败有界重试；持久化语义失败状态和逐素材原始响应，不以processed替代语义完成。不能只加大token上限，因为重复OCR可能继续占满更长输出。

未修改业务代码、记忆库或原始评测结果。复测原始响应、Prompt、调用诊断、源文件SHA保存在data/experiments/atm-bench-20261123/empty-caption-audit/各素材目录。

## 复测摘要

```json
[
  {
    "asset_id": "asset_b14f25fcedea",
    "file_name": "20230403_114939.jpg",
    "success": false,
    "seconds": 80.56988929095678,
    "caption": null,
    "calls": [
      {
        "model": "qwen35-q4km",
        "max_tokens": 2048,
        "status_code": 200,
        "finish_reason": "length",
        "usage": {
          "completion_tokens": 2048,
          "prompt_tokens": 1281,
          "total_tokens": 3329,
          "prompt_tokens_details": {
            "cached_tokens": 0
          }
        },
        "seconds": 80.52106529200682
      }
    ],
    "errors": [
      {
        "type": "OutputTruncatedError",
        "category": "output_truncated"
      }
    ]
  },
  {
    "asset_id": "asset_6e943e457a91",
    "file_name": "20231214_174750.jpg",
    "success": true,
    "seconds": 85.28891241597012,
    "caption": "一人背对镜头站立观看展板，展板上写着“Data Selection for Language Models via Importance Resampling”，列有“Target math data”、“Raw data web crawl”、”Heuristic classification“等学术图表，背景为室内展览空间，顶部有照明灯。",
    "calls": [
      {
        "model": "qwen35-q4km",
        "max_tokens": 2048,
        "status_code": 200,
        "finish_reason": "stop",
        "usage": {
          "completion_tokens": 1046,
          "prompt_tokens": 1281,
          "total_tokens": 2327,
          "prompt_tokens_details": {
            "cached_tokens": 0
          }
        },
        "seconds": 44.04983600002015
      },
      {
        "model": "qwen35-q4km",
        "max_tokens": 2048,
        "status_code": 200,
        "finish_reason": "stop",
        "usage": {
          "completion_tokens": 1050,
          "prompt_tokens": 965,
          "total_tokens": 2015,
          "prompt_tokens_details": {
            "cached_tokens": 0
          }
        },
        "seconds": 41.20621350000147
      }
    ],
    "errors": [
      {
        "type": "ModelOutputFormatError",
        "category": "model_output_format"
      }
    ]
  }
]
```

## OCR限长与有限重试修复

已修改观察器及对应单元测试。正常提示词禁止重复抄写OCR，结果与中文化输入/输出均限定OCR最多1000字符；同一行最多保留2次，连续长片段重复压缩。首轮失败或Caption为空会使用更简洁的图片观察提示词重试，重试OCR提示上限250字符。重试、语义补全与中文化共享最多3次调用预算；最终仍失败则返回None并记录素材路径和调用次数，不提交占位Caption。没有新增数据库迁移或持久化重试队列。

77项相关回归通过（观察器、图片复核、人物视觉模型，以及新增HTTP截断恢复/非重复OCR限长用例）；Ruff及观察器Mypy检查通过。真实复测：纸杯图首轮2048token截断，第二轮383token成功；海报图首轮与中文化均成功。两张图都有非空Caption，OCR分别在1000字符限额内。生成成功不等于OCR事实全部正确，事实准确性另需审核。

验证只写独立诊断产物，未回填记忆库、未重建记忆或重启评测；此前空观察和原始评测结果保留，避免改变基线。

```json
[
  {
    "asset_id": "asset_b14f25fcedea",
    "file_name": "20230403_114939.jpg",
    "success": true,
    "caption": "手持印有复古建筑插画及多段中文励志文字的白色咖啡杯，背景为城市街道，可见绿白相间的公交车、模糊的商铺招牌及斑马线。",
    "ocr_chars": 104,
    "seconds": 100.31009933300084,
    "call_summary": [
      {
        "model": "qwen35-q4km",
        "max_tokens": 2048,
        "status_code": 200,
        "finish_reason": "length",
        "usage": {
          "completion_tokens": 2048,
          "prompt_tokens": 1298,
          "total_tokens": 3346,
          "prompt_tokens_details": {
            "cached_tokens": 0
          }
        },
        "seconds": 80.72605808405206
      },
      {
        "model": "qwen35-q4km",
        "max_tokens": 2048,
        "status_code": 200,
        "finish_reason": "stop",
        "usage": {
          "completion_tokens": 383,
          "prompt_tokens": 1289,
          "total_tokens": 1672,
          "prompt_tokens_details": {
            "cached_tokens": 0
          }
        },
        "seconds": 19.51420037500793
      }
    ],
    "database_write": false
  },
  {
    "asset_id": "asset_6e943e457a91",
    "file_name": "20231214_174750.jpg",
    "success": true,
    "caption": "一张展示学术海报的照片，标题为“通过重要性重采样进行语言模型数据选择”，作者包括 Sang Michael Xie 等人。海报上详细描述了 DSIR 方法，涉及特征空间、重要性权重估计和哈希 n-gram。一名穿着黑色羽绒服的人正背对着镜头，站在海报前观看。背景中可见天花板结构。",
    "ocr_chars": 1000,
    "seconds": 69.08656541601522,
    "call_summary": [
      {
        "model": "qwen35-q4km",
        "max_tokens": 2048,
        "status_code": 200,
        "finish_reason": "stop",
        "usage": {
          "completion_tokens": 989,
          "prompt_tokens": 1298,
          "total_tokens": 2287,
          "prompt_tokens_details": {
            "cached_tokens": 0
          }
        },
        "seconds": 41.33946166699752
      },
      {
        "model": "qwen35-q4km",
        "max_tokens": 2048,
        "status_code": 200,
        "finish_reason": "stop",
        "usage": {
          "completion_tokens": 708,
          "prompt_tokens": 711,
          "total_tokens": 1419,
          "prompt_tokens_details": {
            "cached_tokens": 0
          }
        },
        "seconds": 27.721275000018068
      }
    ],
    "database_write": false
  }
]
```
