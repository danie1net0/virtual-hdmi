<div align="center">

<img src="assets/readme-banner.pt-BR.svg" alt="Monitor virtual — um monitor HDMI virtual para máquinas sem monitor" width="100%">

<br>

<p>
  <img src="https://img.shields.io/badge/Python-3.9+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.9 ou mais novo">
  <a href="https://gitlab.com/danie1net0/virtual-hdmi/-/pipelines"><img src="https://img.shields.io/gitlab/pipeline-status/danie1net0%2Fvirtual-hdmi?branch=master&style=for-the-badge&label=CI" alt="Estado do pipeline"></a>
  <a href="https://gitlab.com/danie1net0/virtual-hdmi/-/pipelines"><img src="https://img.shields.io/gitlab/pipeline-coverage/danie1net0%2Fvirtual-hdmi?branch=master&style=for-the-badge&label=cobertura" alt="Cobertura de testes medida no CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licença-MIT-F2C94C?style=for-the-badge" alt="Licença MIT"></a>
</p>

<sub><a href="https://danie1net0.gitlab.io/virtual-hdmi/pt-BR/">🌐 Site</a> · <a href="README.md">🇺🇸 English</a> · <b>🇧🇷 Português</b></sub>

<br>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="assets/demo-still.webp">
  <img src="assets/demo.webp" alt="O app troca uma área de trabalho GNOME de 1600×900 para uma ultrawide de 1600×680, para 1180×820, de um tablet, e volta, perguntando a cada troca se é para manter a resolução" width="720">
</picture>

</div>

O **Monitor virtual** faz uma saída HDMI ou DisplayPort livre agir como um monitor de verdade.
Assim, uma máquina Linux sem tela ligada continua com o desktop na resolução que você quiser,
pronta para VNC, RDP ou Jump Desktop.

## Por quê

Mini PCs, computadores de placa única (Raspberry Pi, Orange Pi), servidores guardados num canto e
notebooks de tampa fechada costumam rodar sem monitor. Sem ele, a placa de vídeo não sabe quais
resoluções usar, e as ferramentas de acesso remoto recebem uma tela pequena, ou nenhuma. Um dummy
plug HDMI resolve isso no hardware, com uma lista fixa de resoluções. O Monitor virtual resolve no
software, com as resoluções que você escolher.

## Como funciona

1. Ele instala no kernel um **EDID**, os dados que um monitor envia para dizer quais resoluções
   aceita. A saída passa a parecer ligada a um monitor.
2. Um app pequeno e um comando trocam entre essas resoluções e lembram a sua escolha.
3. Qualquer outro tamanho ganha um EDID novo na hora, sem reiniciar.

## Requisitos

- Linux com GTK 4 e libadwaita 1.5 ou mais nova (Debian 13, Ubuntu 24.04, Fedora 40 ou depois).
- Uma saída HDMI ou DisplayPort livre, e sudo (ou doas) uma vez, na configuração.
- Na NVIDIA, os módulos de kernel abertos com `nvidia-drm.modeset=1`.

Máquina virtual já tem tela sem monitor. Para dar a ela um tamanho que o hipervisor não oferece,
instale o app e use `--size` (ou a linha **Other size**): no X11 e nos compositores wlroots (sway,
Hyprland) o tamanho vem na hora; nos outros ele é instalado e vem depois de reiniciar.

## Começar

**1. Instale as dependências**

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1     # Debian, Ubuntu, Pop!_OS, Armbian
sudo dnf install python3-gobject gtk4 libadwaita            # Fedora
sudo pacman -S python-gobject gtk4 libadwaita               # Arch
```

**2. Instale o app**

```sh
curl -fsSL https://gitlab.com/danie1net0/virtual-hdmi/-/raw/master/get.sh | bash
```

Isso coloca o **Virtual monitor** no menu de apps e o comando `virtual-monitor` em
`~/.local/bin`, sem sudo. Rode a mesma linha para atualizar.

**3. Configure o monitor virtual** (uma vez por máquina)

```sh
virtual-monitor --install-edid    # põe o EDID no boot
virtual-monitor --auto-login      # abre o seu desktop no boot, já que não há ninguém para fazer o login
sudo reboot
```

Depois do reboot, conecte pela sua ferramenta de acesso remoto e escolha uma resolução.

## Usar

**No app**, escolha uma resolução. Se você não apertar **Keep** em 15 segundos, a anterior volta,
então uma resolução sem imagem se desfaz sozinha. **Scale** fica salvo para cada resolução. Para um
tamanho que não está na lista, como a tela do computador de onde você conecta, digite-o em **Other
size** (`2880x1800` para um MacBook de 15").

**No terminal:**

```sh
virtual-monitor --list                           # saídas e resoluções
virtual-monitor --apply 2560x1080@59.98          # troca e lembra
virtual-monitor --apply 1920x1080@60.00 --temp   # só troca
virtual-monitor --next                           # próxima resolução, para um atalho de teclado
virtual-monitor --size 2880x1800                 # qualquer tamanho (um novo pede sudo)
virtual-monitor --scale 1.25                     # resolução atual em 125%
```

O `virtual-monitor --help` lista todas as opções. O app acha a sessão do desktop sozinho, então o
comando funciona também pelo SSH enquanto você está logado.

## Sistemas aceitos

| | |
|---|---|
| **Desktops** | GNOME, KDE Plasma, Cinnamon, COSMIC (Pop!_OS), sway, Hyprland, niri, X11 (XFCE, MATE, i3) |
| **Boot** | GRUB, systemd-boot, kernelstub (Pop!_OS), UKI, `extlinux.conf` do U-Boot, Raspberry Pi, Armbian |
| **Login automático** | GDM, SDDM, LightDM, greetd |

## Bom saber

<details>
<summary><b>Resoluções e saídas</b></summary>

<br>

As resoluções padrão são três ultrawide e a tela do iPad Air 11" (2360×1640), para o protocolo
Fluid do Jump Desktop usá-la quando você conecta pelo tablet. Escolha outras com
`--modes '2560x1440 1920x1080'` ou no campo **Modes** da página **Virtual EDID** do app, cujo botão
**Install** faz o mesmo que o `--install-edid`. A configuração escolhe uma saída livre, HDMI
primeiro; `--output DP-1` escolhe outra.

</details>

<details>
<summary><b>Login automático</b></summary>

<br>

Quem estiver na máquina entra no desktop sem senha; o acesso remoto continua com a senha dele.
`--auto-login off` desfaz. Encerrar a sessão a fecha até o próximo boot, então feche só a janela
do acesso remoto, ou abra a sessão de novo com `sudo systemctl restart display-manager` (no greetd,
antes `sudo rm -f /run/greetd.run`). O greetd não inicia servidor X, então precisa do COSMIC ou de
uma sessão Wayland.

</details>

<details>
<summary><b>Tamanhos novos sem reiniciar</b></summary>

<br>

Um tamanho que a saída não lista ganha um EDID novo: a saída desliga por dois segundos e volta com
ele, e ele fica em todo boot. Os tamanhos pedidos antes também ficam no EDID, até nove modos, então
voltar a um deles não pede senha. Isso precisa de um driver que deixe trocar o EDID do kernel (não
os módulos próprios da NVIDIA) e de um kernel sem lockdown, que o Secure Boot liga em algumas
distribuições. Fora disso, ponha o tamanho em `--modes` e reinicie. Sem o monitor virtual
instalado, o xrandr (X11) e o wlr-randr (sway, Hyprland) acrescentam o tamanho, sem senha. O cabeçalho de
[scripts/set-edid.sh](scripts/set-edid.sh) diz como voltar ao EDID instalado.

</details>

<details>
<summary><b>Escala</b></summary>

<br>

Sem escala salva, as resoluções de tablet, como 2360×1640, ficam em 150% e as outras em 100%. No
X11, o Cinnamon muda a escala como o GNOME, o XFCE pela escala de janelas na parte inteira e pelo
DPI das fontes no resto, e o MATE e o i3 não mudam a escala.

</details>

<details>
<summary><b>sway, Hyprland, i3 e outros gerenciadores de janela</b></summary>

<br>

A resolução lembrada volta no login por uma entrada de autostart XDG. Gerenciadores de janela que
não as rodam precisam de `virtual-monitor --restore` na própria configuração de início.

</details>

<details>
<summary><b>Quando não funciona</b></summary>

<br>

O `virtual-monitor --list` diz por que cada backend de desktop falhou. Se o driver ignorar o EDID,
um dummy plug HDMI faz o mesmo papel no hardware.

</details>

<details>
<summary><b>Desfazer, desinstalar e versões</b></summary>

<br>

A configuração edita os arquivos de boot que encontrar e guarda uma cópia `*.before-edid` de cada
um; o cabeçalho de [scripts/install-edid.sh](scripts/install-edid.sh) diz como desfazer. Para
remover o app, acrescente `-s -- --uninstall` depois de `bash` na linha de instalação; para fixar
uma versão, ponha `VERSION=v0.9.0` antes de `bash` ([CHANGELOG.md](CHANGELOG.md)). Num clone,
`bash install.sh` faz o mesmo que a linha de instalação (`--help` lista as opções), e
`python3 virtual-monitor.py` roda o comando.

</details>

<details>
<summary><b>Fazer o seu próprio EDID</b></summary>

<br>

```sh
python3 -m virtual_monitor.edid saida.bin 3440x1440@312 2560x1600 1920x1200:50 --vic 16
```

Cada modo é `LARGURAxALTURA[@CLOCK_MHZ][:HZ_ALVO]`; `--vic` acrescenta modos CEA padrão. O campo
**Modes** do app e o `--modes` aceitam o mesmo formato. Um modo sem clock recebe o clock padrão
(`312`, `297`, `241.5`, `216`, `200`, `148.5` ou `74.25` MHz) mais próximo da taxa. Toda GPU gera
esses; algumas placas, como a Rockchip RK3566, recusam qualquer outro com `NOCLOCK`.
`sudo bash scripts/install-edid.sh saida.bin DP-1` instala um arquivo feito por você.

</details>

<details>
<summary><b>Sessão mais leve para servidor sem monitor</b></summary>

<br>

```sh
sudo bash scripts/install-xfce.sh [usuário]   # XFCE + LightDM com login automático
sudo bash scripts/install-session.sh          # impede o GDM de tomar o seat de volta
```

O GNOME continua instalado. Para voltar, escolha gdm3 em `sudo dpkg-reconfigure gdm3` e depois `sudo reboot`.

</details>

## Desenvolver

```sh
bash install.sh --dev     # liga o app a este checkout
bash tests/run.sh         # todos os testes
bash tests/coverage.sh    # exige 100% (no macOS, veja o cabeçalho do script)
```

Só a biblioteca padrão. O CI roda os testes no Python 3.9 e 3.13 e no bash 3.2, o bash do macOS,
e roda o app em compositores reais de GNOME, Cinnamon, KDE, sway e X11, sem tela.
Veja o [AGENTS.md](AGENTS.md) para a organização do código e as regras.

## Licença

[MIT](LICENSE). Repositório principal no [GitLab](https://gitlab.com/danie1net0/virtual-hdmi);
o [GitHub](https://github.com/danie1net0/virtual-hdmi) é um espelho.
