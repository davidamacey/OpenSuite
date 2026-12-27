<script lang="ts">
  import AudioLines from '@lucide/svelte/icons/audio-lines';
  import BellRing from '@lucide/svelte/icons/bell-ring';
  import BookOpen from '@lucide/svelte/icons/book-open';
  import Captions from '@lucide/svelte/icons/captions';
  import Clapperboard from '@lucide/svelte/icons/clapperboard';
  import Images from '@lucide/svelte/icons/images';
  import LayoutGrid from '@lucide/svelte/icons/layout-grid';
  import MessageCircle from '@lucide/svelte/icons/message-circle';
  import Mic from '@lucide/svelte/icons/mic';
  import Music from '@lucide/svelte/icons/music';
  import Scissors from '@lucide/svelte/icons/scissors';
  import Smartphone from '@lucide/svelte/icons/smartphone';
  import type { IconName } from '#lib/api/types.ts';

  let { name }: { name: IconName } = $props();

  const icons: Record<IconName, typeof Mic> = {
    audio: AudioLines,
    book: BookOpen,
    chat: MessageCircle,
    doorbell: BellRing,
    grid: LayoutGrid,
    music: Music,
    phone: Smartphone,
    photos: Images,
    scissors: Scissors,
    transcript: Captions,
    video: Clapperboard,
    voice: Mic
  };
  const Icon = $derived(icons[name]);
</script>

<Icon size={26} strokeWidth={1.75} aria-hidden="true" />
