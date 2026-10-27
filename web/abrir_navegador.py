"""Espera a API responder na porta 8000 e abre o navegador (iniciar_rapido.bat)."""
import socket, time, webbrowser

for _ in range(120):  # até 2 min — o boot carrega o banco
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", 8000)) == 0:
            webbrowser.open("http://localhost:8000")
            break
    time.sleep(1)
