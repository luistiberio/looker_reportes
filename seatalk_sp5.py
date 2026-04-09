import asyncio
import os
import json
import base64
import requests
import re
from datetime import datetime, timedelta, timezone
from playwright.async_api import async_playwright
from PIL import Image, ImageChops

# ==============================================================================
# CONFIGURAÇÕES DE EVIDÊNCIA E WEBHOOKS
# ==============================================================================

SCREENSHOT_PATH = "looker_evidence.png"
SCREENSHOT_PATH_EXTRA = "looker_evidence_extra.png" 

# Fuso Horário (Brasília UTC-3)
FUSO_BR = timezone(timedelta(hours=-3))

# URLs do Looker (Turnos)
REPORT_URL_T1 = "https://lookerstudio.google.com/s/jrComoFYUHY"   # 06h–14h
REPORT_URL_T2 = "https://lookerstudio.google.com/s/sS1xru1_0LU"   # 14h–21h
REPORT_URL_T3 = "https://lookerstudio.google.com/s/nps1V7Dtudo"   # demais horários

# Webhooks
WEBHOOK_URL = os.environ.get("WEBHOOK_URL") or "https://openapi.seatalk.io/webhook/group/ATSiL-5DRiGnHdV0t2XLlg"
#WEBHOOK_URL = os.environ.get("WEBHOOK_URL") or "https://openapi.seatalk.io/webhook/group/ks-dZEaLQt-1xCOAp54hLQ"
REPORT_URL_EXTRA = "https://lookerstudio.google.com/s/pg9Ho6yKSdk"
WEBHOOK_URL_EXTRA = os.environ.get("WEBHOOK_URL_EXTRA") or "https://openapi.seatalk.io/webhook/group/ATSiL-5DRiGnHdV0t2XLlg"
#WEBHOOK_URL_EXTRA = os.environ.get("WEBHOOK_URL_EXTRA") or "https://openapi.seatalk.io/webhook/group/6968RfmNTh-rKeNcNevEkg"

# ==============================================================================
# LÓGICA DE TRATAMENTO DE IMAGEM E ENVIO
# ==============================================================================

def enviar_webhook_generico(mensagem, url_webhook):
    try:
        requests.post(url_webhook, json={"tag": "text", "text": {"format": 1, "content": mensagem}})
    except Exception as e: print(f"Erro webhook texto: {e}")

def enviar_imagem_generico(caminho_imagem, url_webhook):
    try:
        with open(caminho_imagem, "rb") as f:
            img_b64 = base64.b64encode(f.read()).decode('utf-8')
        requests.post(url_webhook, json={"tag": "image", "image_base64": {"content": img_b64}})
        print(f"Imagem enviada com sucesso para {url_webhook[-8:]}!")
    except Exception as e: print(f"Erro webhook imagem: {e}")

def smart_crop_padded(image_path):
    try:
        im = Image.open(image_path)
        bg = Image.new(im.mode, im.size, im.getpixel((10, 10)))
        diff = ImageChops.difference(im, bg)
        diff = ImageChops.add(diff, diff, 2.0, 0)
        bbox = diff.getbbox()
        if bbox:
            left, top, right, bottom = bbox
            final_box = (max(0, left-20), top, min(im.width, right+20), min(im.height, bottom+50))
            im.crop(final_box).save(image_path)
    except Exception as e: print(f"Erro no crop: {e}")

def escolher_report_por_turno():
    now = datetime.now(FUSO_BR)
    minutos_do_dia = now.hour * 60 + now.minute
    if 6 * 60 + 16 <= minutos_do_dia <= 14 * 60 + 15:
        return REPORT_URL_T1
    elif 14 * 60 + 6 <= minutos_do_dia <= 22 * 60 + 15:
        return REPORT_URL_T2
    else:
        return REPORT_URL_T3

# ==============================================================================
# NAVEGAÇÃO E CAPTURA (PLAYWRIGHT)
# ==============================================================================

async def capturar_looker(url_report, path_salvar, auth_json):
    print(f"Capturando: {url_report}")
    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                storage_state=json.loads(auth_json),
                viewport={'width': 2200, 'height': 3000}
            )
            page = await context.new_page()
            await page.goto(url_report, timeout=100000)
            await asyncio.sleep(20) # Aguarda renderização dos gráficos

            # Limpeza de elementos da interface do Looker para o print ficar limpo
            await page.evaluate("""() => {
                const selectors = ['header', '.ga-sidebar', '#align-lens-view', '.bottomContent', '.paginationPanel', '.lego-report-header', 'div[role="banner"]'];
                selectors.forEach(sel => { document.querySelectorAll(sel).forEach(el => el.style.display = 'none'); });
            }""")
            
            # Tenta capturar apenas o container do gráfico, senão tira print da página toda
            container = page.locator("div.ng2-canvas-container.grid").first
            if await container.count() > 0:
                await container.screenshot(path=path_salvar)
                used_container = True
            else:
                await page.screenshot(path=path_salvar, full_page=True)
                used_container = False

            await browser.close()
            return True, used_container
        except Exception as e:
            print(f"Erro na captura: {e}")
            return False, False

# ==============================================================================
# EXECUÇÃO PRINCIPAL
# ==============================================================================

async def main():
    auth_json = os.environ.get("LOOKER_COOKIES")
    if not auth_json:
        print("Erro: LOOKER_COOKIES não configurado.")
        return

    now = datetime.now(FUSO_BR)
    # Define a janela de execução (Ex: entre o minuto 5 e 12 de cada hora)
    # if 5 <= now.minute <= 12:
    if 1 <= now.minute <= 59:
        print(f"Iniciando envio de evidências às {now.strftime('%H:%M')}...")

        # 1. Evidência Principal (Troca URL conforme turno)
        url_principal = escolher_report_por_turno()
        sucesso, used_cont = await capturar_looker(url_principal, SCREENSHOT_PATH, auth_json)
        if sucesso:
            if not used_cont: smart_crop_padded(SCREENSHOT_PATH)
            enviar_webhook_generico("Segue reporte operacional:", WEBHOOK_URL)
            enviar_imagem_generico(SCREENSHOT_PATH, WEBHOOK_URL)

        # 2. Evidência Extra
        sucesso_ex, used_cont_ex = await capturar_looker(REPORT_URL_EXTRA, SCREENSHOT_PATH_EXTRA, auth_json)
        if sucesso_ex:
            if not used_cont_ex: smart_crop_padded(SCREENSHOT_PATH_EXTRA)
            enviar_webhook_generico("Segue reporte operacional:", WEBHOOK_URL_EXTRA)
            enviar_imagem_generico(SCREENSHOT_PATH_EXTRA, WEBHOOK_URL_EXTRA)
    else:
        print(f"Fora da janela de envio (Minuto atual: {now.minute}).")

if __name__ == "__main__":
    asyncio.run(main())
