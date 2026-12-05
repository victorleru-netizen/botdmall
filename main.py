

import os
import asyncio
import discord
from discord.ext import commands
from discord import app_commands

TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


def barre(pourcentage):
    remplis = round(pourcentage / 5)
    return "🟩" * remplis + "⬛" * (20 - remplis)


def creer_embed(total, envoyes, echecs, terminee=False):
    restants = total - envoyes - echecs
    progression = (envoyes + echecs) / total * 100

    taux_reussite = envoyes / total * 100
    taux_echec = echecs / total * 100

    embed = discord.Embed(
        title="📈 Progression Globale",
        color=discord.Color.green() if terminee else discord.Color.blurple()
    )

    embed.description = (
        f"🟩 **Envoyés :** {envoyes}/{total}\n"
        f"❌ **Échecs :** {echecs}\n"
        f"📥 **Restants :** {restants}\n\n"
        f"**Progression :** {progression:.2f}%\n"
        f"`{barre(progression)}`\n\n"
        f"📊 **Taux de réussite :** {taux_reussite:.2f}%\n"
        f"📉 **Taux d'échec :** {taux_echec:.2f}%\n\n"

    )

    if terminee:
        embed.set_footer(text="Dmall terminée")
    else:
        embed.set_footer(text="Dmall en cours...")

    return embed


class Formulaire(discord.ui.Modal, title="Configuration DMALL"):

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

    def __init__(self):
        super().__init__()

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
                f"Envoyer ce message à **{total} membres** ?\n\n"
                "Réagis avec les boutons ci-dessous :\n\n"
                "✅ pour confirmer\n"
                "❌ pour annuler\n\n"


            ),
            color=discord.Color.orange()
        )

        await interaction.response.send_message(
            embed=embed,
            view=view
        )

        view.message = await interaction.original_response()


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

        await interaction.response.edit_message(
            embed=discord.Embed(
                title="📤 DMALL",
                description="Initialisation du dmall...",
                color=discord.Color.blurple()
            ),
            view=None
        )

        message = await interaction.original_response()

        asyncio.create_task(
            lancer_simulation(
                message,
                self.total,
                self.echecs
            )
        )

        self.stop()

    @discord.ui.button(
        label="Annuler",
        emoji="❌",
        style=discord.ButtonStyle.red
    )
    async def annuler(self, interaction, button):

        await interaction.response.edit_message(
            content="❌ dmall annulée.",
            embed=None,
            view=None
        )

        self.stop()


async def lancer_simulation(message, total, echecs):

    envoyes = 0
    echecs_actuels = 0

    etapes = 30

    for etape in range(1, etapes + 1):

        cible = round(total * etape / etapes)
        cible_echecs = round(echecs * etape / etapes)

        echecs_actuels = cible_echecs
        envoyes = cible - echecs_actuels

        embed = creer_embed(
            total,
            envoyes,
            echecs_actuels
        )

        try:
            await message.edit(embed=embed)
        except discord.HTTPException:
            return

        await asyncio.sleep(0.25)

    embed = creer_embed(
        total,
        total - echecs,
        echecs,
        terminee=True
    )

    try:
        await message.edit(embed=embed)
    except discord.HTTPException:
        pass


@bot.tree.command(
    name="dmall",
    description="Lancer un DMALL"
)
async def dmall(interaction: discord.Interaction):

    await interaction.response.send_modal(Formulaire())


@bot.event
async def on_ready():

    await bot.tree.sync()

    print(f"Connecté : {bot.user}")
    print("Commandes synchronisées.")


if not TOKEN:
    raise RuntimeError("Définis la variable DISCORD_TOKEN.")

bot.run(TOKEN)
