#!/bin/sh
# Câmera "fogo" do simulador: anima uma foto em que só a chama se mexe. Nada aqui pega fogo de verdade.
# Autoria e licença da foto: tests/data/ambiente/CREDITOS.md
set -e
video=/tmp/fogo.mp4
if [ ! -s "$video" ]; then
  # A máscara suaviza a borda do pedaço que balança. Doze segundos bastam: o resto é repetição.
  ffmpeg -loglevel error -y -loop 1 -framerate 10 -i /fogo.jpg \
    -f lavfi -i "color=black:size=520x460:rate=10,drawbox=x=70:y=70:w=380:h=320:color=white:t=fill,boxblur=35:2" \
    -filter_complex "
      [0]crop=640:360:0:90,scale=1280:720,split[fundo][foto];
      [foto]crop=520:460:440:180,eq=eval=frame:brightness='0.1*sin(4*PI*t)+0.05*sin(9*PI*t)':contrast='1+0.15*sin(5*PI*t)'[move];
      [1]format=gray[mascara];
      [move][mascara]alphamerge[chama];
      [fundo][chama]overlay=x='440+9*sin(3*PI*t)':y='180+7*sin(2*PI*t)',noise=alls=6:allf=t" \
    -t 12 -c:v libx264 -preset ultrafast -pix_fmt yuv420p -g 20 -b:v 2500k "$video.parte.mp4"
  mv "$video.parte.mp4" "$video"
fi
exec ffmpeg -loglevel error -re -stream_loop -1 -i "$video" -c copy \
  -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:8554/$MTX_PATH"
