import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';

export type Question = components['schemas']['QuestionOut'];

/** The server's reply to one answer. The endpoint has no response model, so it is typed here. */
export interface AnswerResult {
  is_correct: boolean;
  points_earned: number;
  attempt_number?: number;
  tries_left: number;
  first_blood: boolean;
  first_blood_bonus: number;
  message?: string | null;
}

/** The Blue investigation questions for one exercise, with this team's tries left and answers. */
export const useQuestions = (drillId: number, enabled: boolean) =>
  useQuery({
    queryKey: ['questions', drillId],
    enabled,
    refetchInterval: 15_000,
    queryFn: async () => unwrap(await api.GET('/api/v2/drills/{drill_id}/questions', { params: { path: { drill_id: drillId } } })),
  });

/** Submit one try at a question; refreshes the list and the mission (points and skills change). */
export const useAnswerQuestion = (drillId: number) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ questionId, answer }: { questionId: number; answer: string }) =>
      unwrap(
        await api.POST('/api/v2/drills/{drill_id}/questions/{question_id}/answer', {
          params: { path: { drill_id: drillId, question_id: questionId } },
          body: { answer },
        }),
      ) as AnswerResult,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['questions', drillId] });
      void queryClient.invalidateQueries({ queryKey: ['my-missions'] });
    },
  });
};
