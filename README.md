# Câmera comentada: o vídeo original e depois o comentário, todo dia

## O que é

Todo dia pega o vídeo mais novo do canal [OpenViewer](https://www.tiktok.com/@openviewer) (ou o anterior que ainda não
saiu), mostra o original por alguns segundos e depois o Nei comenta com o vídeo rodando ao fundo. Publica no YouTube
(lives1 e lives3) e no grupo ARCKHÉ AI.VISION do Telegram. O vídeo comentado é do seu autor; o link dele vai na descrição.

Usa o [reelcomenta](https://github.com/linnoff88-dev/arckhe-reelcomenta) para a montagem, o estúdio do HeyGen pela assinatura para
o avatar, `claude -p` para o roteiro e a revisão, `yt-pubx` para o YouTube.

## O processo, do início ao fim

1. ⚙️ Timer diário chama `python3 diario.py`
2. ⚙️ Lista o canal (TikTok; a listagem falha às vezes, então guarda a última boa) e escolhe o mais novo sem usar
3. ⚙️ `reelcomenta.py novo`: baixa o original
4. 🤖 `claude -p` escreve `roteiro.yaml` e `post.json` (`prompts/roteiro.md`)
5. 🤖 Outro `claude -p` revisa o roteiro; reprovou, reescreve uma vez; reprovou de novo, para e avisa
6. ⚙️ Avatar no estúdio do HeyGen, montagem, abertura com o original e áudio a -14 LUFS
7. 🤖 `claude -p` revisor olha os quadros do vídeo final
8. ⚙️ Publica em lives1 e lives3 e responde no tópico do ARCKHÉ AI.VISION; avisa no bot v3
9. 🧠 Se parar, o aviso diz o motivo; `python3 diario.py` retoma de onde parou

`python3 diario.py --status` mostra o que já saiu. `--so-video` monta sem publicar.

## Instalação

```bash
cp deploy/camera-comentada.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now camera-comentada.timer
```

Precisa do `reelcomenta`, `explicavideos`, `cardshorts`, `yt-pubx` e `telegramtopicosindex` na mesma máquina.
`channel_id.txt` é o identificador do canal no TikTok; `config.json` tem canais, grupo e segundos do original.
Teste: `python3 -m unittest tests.test_diario`.

## Limite

Republicar trecho de outro criador, mesmo comentado, pode render aviso de conteúdo reutilizado ou reclamação de
direitos no YouTube. Se o autor pedir, tire o vídeo.
