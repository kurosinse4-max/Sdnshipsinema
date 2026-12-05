import discord
from discord.ext import commands
from discord import ui
import yt_dlp
import asyncio
import os

# إعدادات البوت - يقرأ التوكن من متغيرات البيئة في Railway
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ==========================================
# إعدادات محرك البحث الصوتي (yt-dlp & FFmpeg)
# ==========================================
YTDL_OPTIONS = {
    'format': 'bestaudio/best',
    'noplaylist': True,
    'nocheckcertificate': True,
    'ignoreerrors': False,
    'logtostderr': False,
    'quiet': True,
    'no_warnings': True,
    'default_search': 'ytsearch1',
    'source_address': '0.0.0.0',
}

FFMPEG_OPTIONS = {
    'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': '-vn',
}

ytdl = yt_dlp.YoutubeDL(YTDL_OPTIONS)

# تخزين بيانات السيرفر (قوائم التشغيل + الرومات المؤقتة)
queues = {}
temp_channels = {}       # {channel_id: owner_id}
join_to_create_id = None # يتحدد بأمر الإعداد


def get_queue(guild_id):
    if guild_id not in queues:
        queues[guild_id] = []
    return queues[guild_id]


async def search_track(query: str):
    loop = asyncio.get_event_loop()
    data = await loop.run_in_executor(None, lambda: ytdl.extract_info(query, download=False))
    if 'entries' in data:
        if not data['entries']:
            return None
        data = data['entries'][0]
    return {
        'url': data['url'],
        'title': data.get('title', 'مقطع صوتي غير معروف'),
        'duration': data.get('duration', 0),
        'webpage_url': data.get('webpage_url', '')
    }


def play_next(guild: discord.Guild):
    queue = get_queue(guild.id)
    voice_client = guild.voice_client
    if not voice_client or not voice_client.is_connected():
        return

    if len(queue) > 0:
        next_track = queue.pop(0)
        source = discord.FFmpegPCMAudio(next_track['url'], **FFMPEG_OPTIONS)
        voice_client.play(source, after=lambda e: play_next(guild))


# ==========================================
# 1. لوحة تحكم الميوزك الذكية (بدون إيموجي)
# ==========================================
class MusicSearchModal(ui.Modal, title="تشغيل مقطع صوتي"):
    song_input = ui.TextInput(
        label="اسم الأغنية أو الرابط",
        placeholder="اكتب اسم الأغنية أو الصق الرابط هنا...",
        required=True,
        max_length=200
    )

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.user.voice or not interaction.user.voice.channel:
            return await interaction.response.send_message(
                "يجب أن تكون داخل روم صوتي أولاً لتشغيل الميوزك.", ephemeral=True
            )

        await interaction.response.defer(ephemeral=True)
        user_channel = interaction.user.voice.channel
        voice_client = interaction.guild.voice_client

        if not voice_client:
            voice_client = await user_channel.connect()
        elif voice_client.channel != user_channel:
            await voice_client.move_to(user_channel)

        track = await search_track(self.song_input.value)
        if not track:
            return await interaction.followup.send("لم يتم العثور على نتائج مطابقة.", ephemeral=True)

        queue = get_queue(interaction.guild.id)
        if voice_client.is_playing() or voice_client.is_paused():
            queue.append(track)
            await interaction.followup.send(f"تمت الإضافة لقائمة الانتظار: **{track['title']}**", ephemeral=True)
        else:
            source = discord.FFmpegPCMAudio(track['url'], **FFMPEG_OPTIONS)
            voice_client.play(source, after=lambda e: play_next(interaction.guild))
            await interaction.followup.send(f"يتم الآن تشغيل: **{track['title']}**", ephemeral=True)


class MusicControlView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="تشغيل / بحث", style=discord.ButtonStyle.success, custom_id="music_play_search")
    async def play_button(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(MusicSearchModal())

    @ui.button(label="إيقاف مؤقت", style=discord.ButtonStyle.secondary, custom_id="music_pause")
    async def pause_button(self, interaction: discord.Interaction, button: ui.Button):
        vc = interaction.guild.voice_client
        if vc and vc.is_playing():
            vc.pause()
            await interaction.response.send_message("تم إيقاف الصوت مؤقتاً.", ephemeral=True)
        else:
            await interaction.response.send_message("لا يوجد صوت قيد التشغيل حالياً.", ephemeral=True)

    @ui.button(label="استئناف", style=discord.ButtonStyle.primary, custom_id="music_resume")
    async def resume_button(self, interaction: discord.Interaction, button: ui.Button):
        vc = interaction.guild.voice_client
        if vc and vc.is_paused():
            vc.resume()
            await interaction.response.send_message("تم استئناف التشغيل.", ephemeral=True)
        else:
            await interaction.response.send_message("الصوت ليس متوقفاً مؤقتاً.", ephemeral=True)

    @ui.button(label="تخطي", style=discord.ButtonStyle.secondary, custom_id="music_skip")
    async def skip_button(self, interaction: discord.Interaction, button: ui.Button):
        vc = interaction.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await interaction.response.send_message("تم تخطي المقطع الحالي.", ephemeral=True)
        else:
            await interaction.response.send_message("لا يوجد مقطع لتخطيه.", ephemeral=True)

    @ui.button(label="إيقاف وخروج", style=discord.ButtonStyle.danger, custom_id="music_stop")
    async def stop_button(self, interaction: discord.Interaction, button: ui.Button):
        vc = interaction.guild.voice_client
        queues[interaction.guild.id] = []
        if vc:
            await vc.disconnect()
            await interaction.response.send_message("تم إيقاف التشغيل وخروج البوت من الروم.", ephemeral=True)
        else:
            await interaction.response.send_message("البوت غير موجود في روم صوتي.", ephemeral=True)


# ==========================================
# 2. لوحة تحكم الرومات المؤقتة (Temp Voice)
# ==========================================
class RenameRoomModal(ui.Modal, title="تغيير اسم الروم"):
    new_name = ui.TextInput(label="الاسم الجديد للروم", required=True, max_length=50)

    async def on_submit(self, interaction: discord.Interaction):
        channel = interaction.user.voice.channel
        await channel.edit(name=self.new_name.value)
        await interaction.response.send_message(f"تم تغيير اسم الروم إلى: **{self.new_name.value}**", ephemeral=True)


class LimitRoomModal(ui.Modal, title="تحديد عدد الأعضاء"):
    limit_input = ui.TextInput(label="الحد الأقصى (0 لإلغاء الحد)", placeholder="مثال: 5", required=True, max_length=2)

    async def on_submit(self, interaction: discord.Interaction):
        if not self.limit_input.value.isdigit():
            return await interaction.response.send_message("يرجى إدخال رقم صحيح.", ephemeral=True)
        limit = min(int(self.limit_input.value), 99)
        channel = interaction.user.voice.channel
        await channel.edit(user_limit=limit)
        await interaction.response.send_message(f"تم ضبط الحد الأقصى للأعضاء على: **{limit}**", ephemeral=True)


class TempVoiceControlView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def check_owner(self, interaction: discord.Interaction):
        if not interaction.user.voice or not interaction.user.voice.channel:
            return False, "يجب أن تكون داخل رومك الصوتي المؤقت أولاً."
        channel_id = interaction.user.voice.channel.id
        if temp_channels.get(channel_id) != interaction.user.id:
            return False, "هذا التحكم متاح لصاحب الروم فقط."
        return True, ""

    @ui.button(label="تغيير الاسم", style=discord.ButtonStyle.secondary, custom_id="tv_rename")
    async def rename_btn(self, interaction: discord.Interaction, button: ui.Button):
        ok, msg = self.check_owner(interaction)
        if not ok:
            return await interaction.response.send_message(msg, ephemeral=True)
        await interaction.response.send_modal(RenameRoomModal())

    @ui.button(label="عدد الأعضاء", style=discord.ButtonStyle.secondary, custom_id="tv_limit")
    async def limit_btn(self, interaction: discord.Interaction, button: ui.Button):
        ok, msg = self.check_owner(interaction)
        if not ok:
            return await interaction.response.send_message(msg, ephemeral=True)
        await interaction.response.send_modal(LimitRoomModal())

    @ui.button(label="قفل الروم", style=discord.ButtonStyle.danger, custom_id="tv_lock")
    async def lock_btn(self, interaction: discord.Interaction, button: ui.Button):
        ok, msg = self.check_owner(interaction)
        if not ok:
            return await interaction.response.send_message(msg, ephemeral=True)
        channel = interaction.user.voice.channel
        await channel.set_permissions(interaction.guild.default_role, connect=False)
        await interaction.response.send_message("تم قفل الروم الصوتي.", ephemeral=True)

    @ui.button(label="فتح الروم", style=discord.ButtonStyle.success, custom_id="tv_unlock")
    async def unlock_btn(self, interaction: discord.Interaction, button: ui.Button):
        ok, msg = self.check_owner(interaction)
        if not ok:
            return await interaction.response.send_message(msg, ephemeral=True)
        channel = interaction.user.voice.channel
        await channel.set_permissions(interaction.guild.default_role, connect=True)
        await interaction.response.send_message("تم فتح الروم الصوتي للجميع.", ephemeral=True)


# ==========================================
# أحداث الرومات المؤقتة وأوامر تثبيت اللوحات
# ==========================================
@bot.event
async def on_voice_state_update(member, before, after):
    global join_to_create_id

    if after.channel and join_to_create_id and after.channel.id == join_to_create_id:
        category = after.channel.category
        new_channel = await member.guild.create_voice_channel(
            name=f"روم {member.display_name}",
            category=category
        )
        await new_channel.set_permissions(member, connect=True, manage_channels=True)
        temp_channels[new_channel.id] = member.id
        await member.move_to(new_channel)

    if before.channel and before.channel.id in temp_channels:
        if len(before.channel.members) == 0:
            del temp_channels[before.channel.id]
            await before.channel.delete()


@bot.command()
@commands.has_permissions(administrator=True)
async def setup_music(ctx):
    embed = discord.Embed(
        title="لوحة التحكم بالميوزك",
        description="ادخل أي روم صوتي ثم اضغط على **تشغيل / بحث** لكتابة اسم الأغنية أو الرابط وسيتم تشغيلها فوراً.",
        color=0x111111
    )
    await ctx.send(embed=embed, view=MusicControlView())


@bot.command()
@commands.has_permissions(administrator=True)
async def setup_rooms(ctx, join_channel: discord.VoiceChannel):
    global join_to_create_id
    join_to_create_id = join_channel.id
    embed = discord.Embed(
        title="لوحة التحكم بالرومات المؤقتة",
        description=f"ادخل روم **{join_channel.name}** لإنشاء رومك الصوتي الخاص، واستخدم الأزرار أدناه للتحكم به.",
        color=0x111111
    )
    await ctx.send(embed=embed, view=TempVoiceControlView())


@bot.event
async def on_ready():
    bot.add_view(MusicControlView())
    bot.add_view(TempVoiceControlView())
    print(f"Logged in as {bot.user}")


if __name__ == "__main__":
    bot.run(TOKEN)
