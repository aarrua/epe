# Preparación del entorno (Windows)

Todo se puede instalar solo para el usuario actual. Que no pida administrador no significa que
esté permitido: avisar a sistemas.

## Opción recomendada: GitHub Desktop y VS Code

1. Instalar [GitHub Desktop](https://desktop.github.com/download/) (no el MSI) y
   [Visual Studio Code](https://code.visualstudio.com/download) (**User Installer**).
2. En GitHub Desktop: *File → Clone repository → aarrua/epe*.
3. *Repository → Open in Visual Studio Code*. Si abre otro editor, elegirlo en
   *File → Options → Integrations*.
4. En VS Code, instalar la extensión **Python** de Microsoft.

Flujo de trabajo: **Fetch/Pull origin** antes de empezar; al terminar, **Commit to main** y
**Push origin**.

## Opcional: Git para usar desde VS Code o la terminal

El Git incluido en GitHub Desktop normalmente no está disponible fuera de él. Instalar
[Git for Windows](https://git-scm.com/download/win) (x64 Setup) y dejar las opciones por
defecto, salvo:

| Pantalla | Elegir |
|---|---|
| Default editor | Visual Studio Code |
| Initial branch name | Override: `main` |
| PATH environment | Git from the command line and also from 3rd-party software |
| HTTPS transport backend | La opción de Windows (Secure Channel) |
| Line endings | Checkout Windows-style, commit Unix-style |
| Credential helper | Git Credential Manager |

Si pide contraseña de administrador, cancelar y usar la versión **Portable**.

El repositorio es público y el correo de cada commit se ve. Conviene usar el correo privado de
GitHub (*Settings → Emails*):

```
git config --global user.name "Su Nombre"
git config --global user.email "correo-privado-de-github"
```

## Sin Git

[Descargar el ZIP](https://github.com/aarrua/epe/archive/refs/heads/main.zip). No permite
subir cambios ni traer actualizaciones.
