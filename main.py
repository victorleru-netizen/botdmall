
import os
import asyncio
import logging

import discord
from discord.ext import commands
from discord import app_commands
from aiohttp import web


# ==========================================
# CONFIGURATION
# ==========================================

TOKEN = os.getenv("DISCORD_TOKEN")
PORT = int(os.getenv("PORT", 10000))

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("dmall")

intents = discord.Intents.default()


# ==========================================
# BARRE DE PROGRESSION
# ==========================================

def barre(pourcentage):
    remplis = round(pourcentage / 5)
    remplis = max(0, min(20, remplis))

    return "🟩" * remplis + "⬛" * (20 - remplis)


def creer_embed(total, envoyes, echecs, terminee=False):

    restants = total - envoyes - echecs
    progression = (envoyes + echecs) / total * 100

    taux_reussite = envoyes / total * 100
    taux_echec = echecs / total * 100

    embed = discord.Embed(
        title="📈 Progression Globale",
        color=(
            discord.Color.green()
            if terminee
            else discord.Color.blurple()
        )
    )

    embed.description = (
        f"🟩 **Réussites :** {envoyes}/{total}\n"
        f"❌ **Échecs  :** {echecs}\n"
        f"📥 **Restants :** {restants}\n\n"
        f"**Progression :** {progression:.2f}%\n"
        f"`{barre(progression)}`\n\n"
        f"📊 **Taux de réussite :** {taux_reussite:.2f}%\n"
        f"📉 **Taux d'échec :** {taux_echec:.2f}%\n\

    embed.set_footer(
        text=(
            "Dmall terminée"
            if terminee
            else "Dmall en cours..."
        )
    )

    return embed


# ==========================================
# SERVEUR WEB POUR RENDER
# ==========================================

class AnnonceBot(commands.Bot):

    def __init__(self):

        super().__init__(
            command_prefix="!",
            intents=intents
        )

        self.web_runner = None

    async def setup_hook(self):

        # Démarrage du serveur HTTP
        app = web.Application()

        async def health(request):
            return web.Response(
                text="Bot Discord en ligne !"
            )

        app.router.add_get("/", health)
        app.router.add_get("/health", health)

        self.web_runner = web.AppRunner(app)

        await self.web_runner.setup()

        site = web.TCPSite(
            self.web_runner,
            "0.0.0.0",
            PORT
        )

        await site.start()

        log.info(
            "WEB SERVER OK - PORT %s",
            PORT
        )

        # Synchronisation des commandes Discord
        await self.tree.sync()

        log.info("Commandes synchronisées.")

    async def close(self):

        if self.web_runner:
            await self.web_runner.cleanup()

        await super().close()


bot = AnnonceBot()


# ==========================================
# CONNEXION DISCORD
# ==========================================

@bot.event
async def on_ready():

    log.info("Connecté en tant que %s", bot.user)


# ==========================================
# FORMULAIRE
# ==========================================

class Formulaire(
    discord.ui.Modal,
    title="Configuration DMALL"
):

    total = discord.ui.TextInput(
        label="Nombre de destinataires",
        placeholder="Exemple : 2150",
        default="2150",
        max_length=5
    )

    echecs = discord.ui.TextInput(
        label="Nombre d'échecs",
        placeholder="Exemple : 17",
        default="17",
        max_length=5
    )

    async def on_submit(self, interaction):

        try:

            total = int(self.total.value)
            echecs = int(self.echecs.value)

            if not 1 <= total <= 10000:
                raise ValueError

            if not 0 <= echecs <= total:
                raise ValueError

        except ValueError:

            return await interaction.response.send_message(
                "❌ Valeurs invalides. Vérifie les nombres.",
                ephemeral=True
            )

        view = Confirmation(
            interaction.user.id,
            total,
            echecs
        )

        embed = discord.Embed(
            title="📨 Confirmation DMALL",
            description=(
                f"Destinataires  : **{total}**\n\n"
                "✅ Confirmer la simulation\n"
                "❌ Annuler la simulation\n\n"
                "⚠️ Aucun message privé ne sera envoyé."
            ),
            color=discord.Color.orange()
        )

        await interaction.response.send_message(
            embed=embed,
            view=view,
            ephemeral=True
        )

        view.message = await interaction.original_response()


# ==========================================
# BOUTONS DE CONFIRMATION
# ==========================================

class Confirmation(discord.ui.View):

    def __init__(self, auteur_id, total, echecs):

        super().__init__(timeout=60)

        self.auteur_id = auteur_id
        self.total = total
        self.echecs = echecs
        self.message = None

    async def interaction_check(self, interaction):

        if interaction.user.id != self.auteur_id:

            await interaction.response.send_message(
                "Cette confirmation ne t'appartient pas.",
                ephemeral=True
            )

            return False

        return True

    async def on_timeout(self):

        if self.message:

            try:

                await self.message.edit(
                    content="⏰ Confirmation expirée.",
                    embed=None,
                    view=None
                )

            except discord.HTTPException:
                pass

    @discord.ui.button(
        label="Confirmer",
        emoji="✅",
        style=discord.ButtonStyle.green
    )
    async def confirmer(self, interaction, button):

        embed = discord.Embed(
            title="📤 DMALL",
            description="Initialisation de la simulation...",
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=None
        )

        message = interaction.message

        self.stop()

        asyncio.create_task(
            lancer_simulation(
                message,
                self.total,
                self.echecs
            )
        )

    @discord.ui.button(
        label="Annuler",
        emoji="❌",
        style=discord.ButtonStyle.red
    )
    async def annuler(self, interaction, button):

        await interaction.response.edit_message(
            content="❌ Dmall annulée.",
            embed=None,
            view=None
        )

        self.stop()


# ==========================================
# SIMULATION INTERACTIVE
# ==========================================

async def lancer_simulation(message, total, echecs):

    etapes = 30

    try:

        for etape in range(1, etapes + 1):

            progression = etape / etapes

            traites = round(total * progression)

            echecs_actuels = round(
                echecs * progression
            )

            envoyes = traites - echecs_actuels

            embed = creer_embed(
                total,
                envoyes,
                echecs_actuels
            )

            await message.edit(embed=embed)

            await asyncio.sleep(1)

        # Bilan final

        embed = creer_embed(
            total,
            total - echecs,
            echecs,
            terminee=True
        )

        await message.edit(embed=embed)

    except discord.NotFound:

        log.warning("Message de simulation supprimé.")

    except discord.HTTPException:

        log.exception("Erreur lors de la mise à jour Discord.")

    except Exception:

        log.exception("Erreur inattendue pendant le Dmall.")


# ==========================================
# COMMANDE /DMALL
# ==========================================

@bot.tree.command(
    name="dmall",
    description="Lancer un DMALL"
)
async def dmall(interaction: discord.Interaction):

    await interaction.response.send_modal(
        Formulaire()
    )


# ==========================================
# DÉMARRAGE
# ==========================================

if __name__ == "__main__":

    if not TOKEN:

        raise RuntimeError(
            "Token manquant : configure DISCORD_TOKEN sur Render."
        )

    bot.run(TOKEN)
