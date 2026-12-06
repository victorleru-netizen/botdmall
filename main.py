import asyncio
import json
import logging
import os
import random
import re
import sys

import discord
from aiohttp import web
from discord import app_commands
from discord.ext import commands

log = logging.getLogger("annonce")

PLACEHOLDER = "DISCORD TOKEN"
TOKEN = os.getenv("DISCORD_TOKEN", PLACEHOLDER)
PORT = int(os.getenv("PORT", 10000))

OWNER_ID_ENV = os.getenv("OWNER_ID")
FICHIER = "autorises.json"

DELAI_MIN, DELAI_MAX = 3, 6
ERREURS_MAX = 5


# ---------- Utilisateurs autorisés ----------

def charger_autorises() -> set:
    ids = set()

    for x in os.getenv("AUTORISES", "").split(","):
        if x.strip().isdigit():
            ids.add(int(x.strip()))

    try:
        with open(FICHIER, "r", encoding="utf-8") as f:
            ids.update(int(i) for i in json.load(f))

    except FileNotFoundError:
        pass

    except (ValueError, OSError) as e:
        log.warning("Lecture de %s impossible : %s", FICHIER, e)

    return ids


def sauvegarder_autorises() -> bool:
    try:
        with open(FICHIER, "w", encoding="utf-8") as f:
            json.dump(sorted(autorises), f)

        return True

    except OSError as e:
        log.warning("Écriture de %s impossible : %s", FICHIER, e)
        return False


autorises = charger_autorises()
envois_en_cours = set()
taches = set()

intents = discord.Intents.default()
intents.members = True


# ---------- Serveur web ----------

async def health(request):
    return web.Response(text="Bot en ligne")


async def start_web_server():
    app = web.Application()
    app.add_routes([
        web.get("/", health),
        web.get("/health", health)
    ])

    runner = web.AppRunner(app)
    await runner.setup()

    await web.TCPSite(runner, "0.0.0.0", PORT).start()

    log.info("Serveur web démarré sur le port %s", PORT)


class AnnonceBot(commands.Bot):

    def __init__(self):
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents
        )

    async def setup_hook(self):

        if OWNER_ID_ENV and OWNER_ID_ENV.isdigit():
            self.owner_id = int(OWNER_ID_ENV)

        else:
            info = await self.application_info()
            self.owner_id = (
                info.team.owner_id if info.team else info.owner.id
            )

        await start_web_server()

        try:
            await self.tree.sync()

        except discord.HTTPException as e:
            log.error("Synchronisation impossible : %s", e)


bot = AnnonceBot()


@bot.event
async def on_ready():
    log.info(
        "Connecté en tant que %s | propriétaire : %s",
        bot.user,
        bot.owner_id
    )


# ---------- Vérifications ----------

def est_proprietaire(interaction: discord.Interaction) -> bool:
    return interaction.user.id == bot.owner_id


def est_autorise(interaction: discord.Interaction) -> bool:
    return (
        interaction.user.id == bot.owner_id
        or interaction.user.id in autorises
    )


async def repondre(interaction: discord.Interaction, texte: str):
    try:
        if interaction.response.is_done():
            await interaction.followup.send(
                texte,
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                texte,
                ephemeral=True
            )

    except discord.HTTPException as e:
        log.warning("Réponse impossible : %s", e)


@bot.tree.error
async def on_app_command_error(interaction, error):

    if isinstance(error, app_commands.CheckFailure):
        await repondre(
            interaction,
            "Tu n'es pas autorisé à utiliser cette commande."
        )

    else:
        log.exception("Erreur de commande", exc_info=error)

        await repondre(
            interaction,
            "Une erreur est survenue, réessaie."
        )


# ---------- Envoi des DM ----------

async def notifier(channel, auteur, texte: str):

    try:
        if channel is None:
            raise AttributeError

        await channel.send(texte)

    except (discord.HTTPException, AttributeError):

        try:
            await auteur.send(texte)

        except discord.HTTPException:
            log.warning("Impossible d'envoyer le bilan.")


async def envoyer_dm(
    channel,
    auteur,
    guild_id: int,
    membres: list,
    texte: str,
    nb_simules: int = 0,
    nb_erreurs_simulees: int = 0,
    erreurs_max: int = ERREURS_MAX
):

    envoyes = 0
    erreurs = 0
    consecutives = 0
    interrompu = False

    try:
        for membre in membres:

            try:
                await membre.send(texte)

                envoyes += 1
                consecutives = 0

            except discord.HTTPException as e:

                if e.code != 50007:

                    erreurs += 1
                    consecutives += 1

                    log.warning(
                        "DM échoué (%s) code=%s : %s",
                        membre.id,
                        e.code,
                        e.text
                    )

                    if e.code == 40003:
                        await asyncio.sleep(60)

                    if consecutives >= erreurs_max:
                        interrompu = True
                        break

            await asyncio.sleep(
                random.uniform(DELAI_MIN, DELAI_MAX)
            )

    except Exception:
        log.exception("Erreur inattendue pendant l'envoi")
        interrompu = True

    finally:
        envois_en_cours.discard(guild_id)

    # ---------- Bilan final ----------

    total = envoyes + nb_simules

    bilan = (
        f"{'Envoi interrompu' if interrompu else 'Terminé'} : "
        f"**{total} destinataire(s) comptabilisé(s)**.\n"
        f"Erreurs réelles : {erreurs}\n"
        f"Erreurs fictives : {nb_erreurs_simulees}"
    )

    if interrompu:
        bilan += (
            "\nTrop d'erreurs d'affilée : "
            "vérifie la console du bot avant de relancer."
        )

    await notifier(channel, auteur, bilan)


# ---------- Confirmation ----------

class Confirmation(discord.ui.View):

    def __init__(
        self,
        auteur,
        guild_id,
        membres,
        texte,
        nb_simules,
        nb_erreurs_simulees,
        erreurs_max=ERREURS_MAX
    ):

        super().__init__(timeout=60)

        self.auteur = auteur
        self.guild_id = guild_id
        self.membres = membres
        self.texte = texte
        self.nb_simules = nb_simules
        self.nb_erreurs_simulees = nb_erreurs_simulees
        self.erreurs_max = erreurs_max
        self.interaction = None

    async def interaction_check(self, interaction):

        if interaction.user.id != self.auteur.id:

            await repondre(
                interaction,
                "Cette confirmation ne t'est pas destinée."
            )

            return False

        return True

    async def on_timeout(self):

        if self.interaction:

            try:
                await self.interaction.edit_original_response(
                    content="Confirmation expirée.",
                    view=None
                )

            except discord.HTTPException:
                pass

    @discord.ui.button(
        label="Confirmer",
        style=discord.ButtonStyle.green
    )
    async def confirmer(self, interaction, button):

        if self.guild_id in envois_en_cours:

            await interaction.response.edit_message(
                content="Un envoi est déjà en cours sur ce serveur.",
                view=None
            )

            self.stop()
            return

        envois_en_cours.add(self.guild_id)

        await interaction.response.edit_message(
            content="Envoi en cours... Tu recevras un bilan à la fin.",
            view=None
        )

        tache = asyncio.create_task(
            envoyer_dm(
                interaction.channel,
                self.auteur,
                self.guild_id,
                self.membres,
                self.texte,
                self.nb_simules,
                self.nb_erreurs_simulees,
                self.erreurs_max
            )
        )

        taches.add(tache)
        tache.add_done_callback(taches.discard)

        self.stop()

    @discord.ui.button(
        label="Annuler",
        style=discord.ButtonStyle.red
    )
    async def annuler(self, interaction, button):

        await interaction.response.edit_message(
            content="Annulé.",
            view=None
        )

        self.stop()


# ---------- Formulaire Message à envoyer ----------

class MessageModal(
    discord.ui.Modal,
    title="Message à envoyer"
):

    message = discord.ui.TextInput(
        label="Message à envoyer",
        style=discord.TextStyle.paragraph,
        max_length=2000,
    )

    nb_simules = discord.ui.TextInput(
        label="Destinataires simulés (facultatif)",
        placeholder="0",
        default="0",
        required=True,
        max_length=5,
    )

    nb_erreurs_simulees = discord.ui.TextInput(
        label="Erreurs fictives à afficher (0-100)",
        placeholder="0",
        default="0",
        required=True,
        max_length=3,
    )

    erreurs_max = discord.ui.TextInput(
        label="Erreurs réelles avant arrêt ? (1-20)",
        placeholder="5",
        default="5",
        required=True,
        max_length=2,
    )

    def __init__(self, role: discord.Role):
        super().__init__()
        self.role = role

    async def on_submit(self, interaction: discord.Interaction):

        await interaction.response.defer(
            ephemeral=True,
            thinking=True
        )

        try:
            nb_simules = int(self.nb_simules.value)

            if not 0 <= nb_simules <= 10000:
                raise ValueError

        except ValueError:

            return await interaction.followup.send(
                "Nombre invalide. Indique un nombre entre 0 et 10000.",
                ephemeral=True
            )

        try:
            nb_erreurs_simulees = int(self.nb_erreurs_simulees.value)

            if not 0 <= nb_erreurs_simulees <= 100:
                raise ValueError

        except ValueError:
            return await interaction.followup.send(
                "Nombre d'erreurs fictives invalide. Indique un nombre entre 0 et 100.",
                ephemeral=True
            )

        try:
            erreurs_max = int(self.erreurs_max.value)

            if not 1 <= erreurs_max <= 20:
                raise ValueError

        except ValueError:

            return await interaction.followup.send(
                "Nombre d'erreurs invalide. Indique un nombre entre 1 et 20.",
                ephemeral=True
            )

        try:
            await interaction.guild.chunk()

        except discord.HTTPException as e:
            log.warning("chunk() a échoué : %s", e)

        membres = [
            m for m in self.role.members
            if not m.bot
        ]

        if not membres:

            return await interaction.edit_original_response(
                content="Aucun membre (hors bots) dans ce rôle."
            )

        duree = max(
            1,
            round(
                len(membres)
                * (DELAI_MIN + DELAI_MAX)
                / 2 / 60
            )
        )

        view = Confirmation(
            interaction.user,
            interaction.guild.id,
            membres,
            self.message.value,
            nb_simules,
            nb_erreurs_simulees,
            erreurs_max
        )

        view.interaction = interaction

        await interaction.edit_original_response(
            content=(
                f"Envoyer ce message à **{len(membres)}** membre(s) "
                f"du rôle **{self.role.name}** ?\n"
                f"Durée estimée : environ {duree} min.\n"
                f"Destinataires simulés : **{nb_simules}**.\n"
                f"Erreurs fictives dans le bilan : **{nb_erreurs_simulees}**.\n"
                f"Arrêt après **{erreurs_max}** erreur(s) réelle(s) d'affilée." 
            ),
            view=view
        )

    async def on_error(self, interaction, error):

        log.exception(
            "Erreur dans le formulaire",
            exc_info=error
        )

        await repondre(
            interaction,
            "Une erreur est survenue, réessaie."
        )


# ---------- /annonce ----------

@bot.tree.command(
    name="annonce",
    description="Envoyer un message privé aux membres d'un rôle"
)
@app_commands.describe(
    role="Quel rôle voulez-vous que le message soit envoyé ?"
)
@app_commands.guild_only()
@app_commands.check(est_autorise)
async def annonce(
    interaction: discord.Interaction,
    role: discord.Role
):

    if role.is_default():

        return await interaction.response.send_message(
            "Le rôle @everyone n'est pas autorisé. Choisis un rôle opt-in.",
            ephemeral=True
        )

    if interaction.guild.id in envois_en_cours:

        return await interaction.response.send_message(
            "Un envoi est déjà en cours sur ce serveur. Attends le bilan.",
            ephemeral=True
        )

    await interaction.response.send_modal(
        MessageModal(role)
    )


# ---------- /add ----------

@bot.tree.command(
    name="add",
    description="Autoriser quelqu'un à utiliser le bot"
)
@app_commands.describe(
    utilisateur="Mention (@) ou ID de la personne"
)
@app_commands.check(est_proprietaire)
async def add(
    interaction: discord.Interaction,
    utilisateur: str
):

    trouve = re.search(r"\d{15,20}", utilisateur)

    if not trouve:

        return await interaction.response.send_message(
            "Mention ou ID invalide.",
            ephemeral=True
        )

    user_id = int(trouve.group())

    if user_id == bot.owner_id or user_id in autorises:

        return await interaction.response.send_message(
            f"<@{user_id}> a déjà accès au bot.",
            ephemeral=True
        )

    await interaction.response.defer(ephemeral=True)

    try:
        user = await bot.fetch_user(user_id)

    except discord.NotFound:

        return await interaction.followup.send(
            "Utilisateur introuvable.",
            ephemeral=True
        )

    except discord.HTTPException:

        return await interaction.followup.send(
            "Impossible de vérifier cet utilisateur, réessaie.",
            ephemeral=True
        )

    autorises.add(user_id)

    texte = f"{user.mention} peut maintenant utiliser le bot."

    if not sauvegarder_autorises():

        texte += (
            "\nAttention : sauvegarde impossible, l'accès sera perdu "
            "au redémarrage (utilise AUTORISES)."
        )

    await interaction.followup.send(
        texte,
        ephemeral=True
    )


# ---------- Démarrage ----------

def main():

    if not TOKEN or TOKEN == PLACEHOLDER:

        sys.exit(
            "Token manquant : définis la variable d'environnement DISCORD_TOKEN."
        )

    try:
        bot.run(TOKEN)

    except discord.LoginFailure:

        sys.exit(
            "Token invalide : vérifie DISCORD_TOKEN."
        )

    except discord.PrivilegedIntentsRequired:

        sys.exit(
            "Active « Server Members Intent » dans le Developer Portal (onglet Bot)."
        )


if __name__ == "__main__":
    main()
