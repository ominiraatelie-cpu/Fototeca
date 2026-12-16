# Modelos de rosto

Os arquivos `.onnx` (YuNet + SFace, ~38 MB) não ficam no repositório.
O workflow do GitHub Actions baixa os dois do OpenCV Zoo e confere o
SHA-256 antes de testar e gerar o instalador. Para rodar localmente,
baixe os mesmos arquivos para esta pasta:

- `face_detection_yunet_2023mar.onnx` (YuNet, MIT)
  https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
  SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`
- `face_recognition_sface_2021dec.onnx` (SFace, Apache-2.0)
  https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx
  SHA-256 `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79`

Licenças em `../licencas/`.
