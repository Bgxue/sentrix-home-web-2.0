# ATM视频末帧抽取失败诊断

## 结论

两段失败视频均在最后一个计划采样点失败。video_keyframes.py:62 将输入侧seek时间格式化为三位小数，四舍五入到末帧PTS之后。FFmpeg 9.0.2没有可输出帧，在EOF初始化JPEG编码器时又报告limited-range YUV不符合MJPEG要求。错误主触发点为末帧边界精度，像素格式错误是空输出路径中暴露的编码兼容问题。

| 视频 | 计划末帧时间 | 实际末帧PTS | 当前-ss |
|---|---:|---:|---:|
| 20240615_132619 | 30.415538518 | 30.415533 | 30.416 |
| 20240801_201540 | 13.179833333 | 13.179833 | 13.180 |

## 对照复现

- 6个计划采样点中，前4个正常，2个末帧用原命令串行稳定失败。
- 仅添加-threads:v 1仍失败，不能归因于并发或线程资源不足。
- 仅添加-pix_fmt yuvj420p返回码为0，但两个末帧都没有输出文件，属于空输出，并未修复。
- 使用9位小数、真实末帧PTS、向下保留三位小数、回退1毫秒，两个末帧全部成功，且无需改变像素格式。
- ffprobe完整解码分别读取913帧和396帧，最后几帧均为720x480/yuv420p/tv；没有证据表明视频损坏。

## 放大影响

extract_video_scenes.py先抽完所有帧，再在第二个循环构建场景和观察。末帧抛错会中止整段流程：前2张已经保存的派生资产也没有进入后续观察构建。两段视频各留下2个派生资产但无Observation，与postflight检查一致。import_assets.py:709捕获异常并记录reason，因此原始素材processed不等同于视频语义完整。

## 建议修复（本轮未实施）

1. 保留更高seek精度；末帧按实际PTS/帧索引定位，并有受控的临近帧回退。不能仅依靠全局减固定时长。
2. 明确JPEG输出色彩范围与像素格式，避免EOF时协商报错掩盖真实原因；继续检查输出文件存在且非空，不能只判断退出码。
3. 记录失败scene与时间点，支持重试；避免一张末帧失败阻止所有已成功帧建立观察。
4. 将视频处理完整性与任务状态绑定，不用processed总数冒充完整成功。

## 对照明细

```json
[
  {
    "video": "20240615_132619",
    "test": "rounded-3",
    "seek": "30.416",
    "last_pts": "30.415533",
    "returncode": 234,
    "output_exists": false,
    "bytes": 0,
    "stderr": "[mjpeg @ 0x126e08290] Non full-range YUV is non-standard, set strict_std_compliance to at most unofficial to use it.\n[mjpeg @ 0x137813e50] ff_frame_thread_encoder_init failed\n[vost#0:0/mjpeg @ 0x137813670] [enc:mjpeg @ 0x137813de0] Error while opening encoder - maybe incorrect parameters such as bit_rate, rate, width or height.\n[vf#0:0 @ 0x13800a000] Error sending frames to consumers: Invalid argument\n[vf#0:0 @ 0x13800a000] Task finished with error code: -22 (Invalid argument)\n[vf#0:0 @ 0x13800a000] Terminating thread with return code -22 (Invalid argument)\n[vost#0:0/mjpeg @ 0x137813670] [enc:mjpeg @ 0x137813de0] Could not open encoder before EOF\n[vost#0:0/mjpeg @ 0x137813670] Task finished with error code: -22 (Invalid argument)\n[vost#0:0/mjpeg @ 0x137813670] Terminating thread with return code -22 (Invalid argument)\n[out#0/image2 @ 0x137812ce0] Nothing was written into output file, because at least one of its streams received no packets.\n"
  },
  {
    "video": "20240615_132619",
    "test": "planned-9",
    "seek": "30.415538518",
    "last_pts": "30.415533",
    "returncode": 0,
    "output_exists": true,
    "bytes": 49565,
    "stderr": ""
  },
  {
    "video": "20240615_132619",
    "test": "actual-last-pts",
    "seek": "30.415533",
    "last_pts": "30.415533",
    "returncode": 0,
    "output_exists": true,
    "bytes": 49565,
    "stderr": ""
  },
  {
    "video": "20240615_132619",
    "test": "floor-3",
    "seek": "30.415",
    "last_pts": "30.415533",
    "returncode": 0,
    "output_exists": true,
    "bytes": 49565,
    "stderr": ""
  },
  {
    "video": "20240615_132619",
    "test": "minus-1ms",
    "seek": "30.414539",
    "last_pts": "30.415533",
    "returncode": 0,
    "output_exists": true,
    "bytes": 49565,
    "stderr": ""
  },
  {
    "video": "20240801_201540",
    "test": "rounded-3",
    "seek": "13.180",
    "last_pts": "13.179833",
    "returncode": 234,
    "output_exists": false,
    "bytes": 0,
    "stderr": "[mjpeg @ 0x11ee19940] Non full-range YUV is non-standard, set strict_std_compliance to at most unofficial to use it.\n[mjpeg @ 0x128006320] ff_frame_thread_encoder_init failed\n[vost#0:0/mjpeg @ 0x128005af0] [enc:mjpeg @ 0x1280062b0] Error while opening encoder - maybe incorrect parameters such as bit_rate, rate, width or height.\n[vf#0:0 @ 0x12880ca00] Error sending frames to consumers: Invalid argument\n[vf#0:0 @ 0x12880ca00] Task finished with error code: -22 (Invalid argument)\n[vf#0:0 @ 0x12880ca00] Terminating thread with return code -22 (Invalid argument)\n[vost#0:0/mjpeg @ 0x128005af0] [enc:mjpeg @ 0x1280062b0] Could not open encoder before EOF\n[vost#0:0/mjpeg @ 0x128005af0] Task finished with error code: -22 (Invalid argument)\n[vost#0:0/mjpeg @ 0x128005af0] Terminating thread with return code -22 (Invalid argument)\n[out#0/image2 @ 0x128004ac0] Nothing was written into output file, because at least one of its streams received no packets.\n"
  },
  {
    "video": "20240801_201540",
    "test": "planned-9",
    "seek": "13.179833333",
    "last_pts": "13.179833",
    "returncode": 0,
    "output_exists": true,
    "bytes": 53192,
    "stderr": ""
  },
  {
    "video": "20240801_201540",
    "test": "actual-last-pts",
    "seek": "13.179833",
    "last_pts": "13.179833",
    "returncode": 0,
    "output_exists": true,
    "bytes": 53192,
    "stderr": ""
  },
  {
    "video": "20240801_201540",
    "test": "floor-3",
    "seek": "13.179",
    "last_pts": "13.179833",
    "returncode": 0,
    "output_exists": true,
    "bytes": 53192,
    "stderr": ""
  },
  {
    "video": "20240801_201540",
    "test": "minus-1ms",
    "seek": "13.178833",
    "last_pts": "13.179833",
    "returncode": 0,
    "output_exists": true,
    "bytes": 53192,
    "stderr": ""
  }
]
```

本轮只写诊断产物和文档；没有修改业务代码、原视频、记忆库或评测结果，没有重新启动任何评测。

## 修复交付

已修改`video_keyframes.py`：seek使用9位小数；明确JPEG全范围像素格式；失败时仅对末尾两帧区间的请求探测真实末帧PTS并重试一次。普通场景失败不替换为末帧。产物先写独立临时文件，校验非空后通过既有删除屏障发布，失败清理临时产物并保留已有正式文件。

自动化回归：关键帧、视频场景与转码共24项通过；既有文件发布删除屏障1项通过。新增真实NTSC短视频验证精确末帧及EOF重试，并与按帧号提取的最后一帧逐字节比较。两段ATM原视频6个计划点全部抽取成功，另2次EOF重试成功。诊断产物位于`data/experiments/atm-bench-20261123/ffmpeg-fix-validation/`。

没有重新构建记忆或启动QA；原评测结果保留。原图空Caption与视频处理状态完整性属于其他问题，本次不扩展修改。
